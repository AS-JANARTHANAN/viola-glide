"""Viola uses screens like a person: the phone (product search, forms, Cash-on-Delivery orders) and the laptop.

Laptop: one live takeover at a time (_run_laptop), from "take over" until the user stops it. Every task in it is a loop:
look (laptop_screen.py: window, elements, terminal text, picture) -> decide (screen_plan.py) -> act -> check on the new
screen. Messages travel over screen_link.py (Firestore when that is down).

Phone, flow per task (one at a time; urgent first, then oldest; everything else Viola does keeps running in parallel):
1. The phone switches its accessibility service on (wa_tools command "screen_start"); it reports "ready".
2. Optional deep link first (e.g. a Flipkart search URL): skips several taps, the biggest speed win.
3. Loop: the phone sends the screen as numbered lines -> a fast Groq model picks ONE action (JSON) -> the phone does
   it -> new screen. When the screen has almost no readable text, a screenshot goes to Gemini vision instead.
4. What sends, posts, deletes, installs or orders: the phone app refuses it, words the question itself and makes a number for it. The
   question stands on the phone (and in the takeover bar here); a pressed Yes sends the same step again with that number, which the
   phone takes once, for the same button on the same screen (_Phone.send, Risk.kt). It also refuses payment choices other than COD
   and OTP/password fields.
5. The phone switches the service off at the end, so UPI apps work normally again.

Free tier budget: each step is ~1.5-2.5K tokens; Groq allows 8K tokens/minute per model, so steps rotate over three
models (~10 steps/minute). Vision steps use Gemini lite models (shared daily quota), so they're the exception.
"""
from __future__ import annotations

import itertools
import json
import os
import queue
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from store import firestore

import devices
import memory
import app_keys
import allowed
import app_notes
import blender_work
import app_tips
import doctor
import my_notes
import routines
import updates
import brains
import icons
import oai_tools
import phone_quick
import outside
import paths
import risk
import screen_link
import screen_local
import screen_plan
import stay
import sync_paths
import tools
import wa_tools
from phone_prompt import EDIT_PROMPT, PROMPT
from step_words import _in_words, _said, _step_label, short_label
from wa_tools import _me

MAX_STEPS = 30
STEP_TIMEOUT = 12.0
APPROVAL_WAIT = 300.0
KEEPALIVE = 45.0  # the phone ends a task after 90 s without a command
HOLD = 120.0  # hold the phone session open during a call for follow-ups
STALE_JOB = 600  # seconds: voice jobs older than this (e.g. while the brain was restarting) are dropped
# "tap the 3rd link", "scroll a little", "go back": one action on the current screen, then done (no wandering).
DIRECT = re.compile(r"^\s*(please\s+)?(scroll|tap|click|touch|press|open|select|go back|back|type|enter|drag|swipe)\b", re.I)
# pressing these again right away is what people do: the next page, one more, a digit
AGAIN = re.compile(r"\b(?:next|previous|prev|more|again|twice|times|add|new|plus|minus|increase|decrease|zoom|in|out|up|down|left|right|forward|back|undo|redo|ok|yes|"
                   r"continue|skip|retry|refresh|\d+)\b|^\W*[+\-<>\d]", re.I)
OLD_PHONE = ("The Viola app on your phone is too old to ask you before \u201c{}\u201d, so I didn't press it. Update the app: Viola on this PC, Connect a phone. "
             "Or press it yourself.")
ORDER_BUTTON = re.compile(r"place (your )?order|confirm (the )?order|buy now|complete (the )?order|order now", re.I)


@dataclass(order=True)
class Job:
    rank: tuple
    goal: str = field(compare=False)
    start_url: str = field(compare=False, default="")
    thread: str | None = field(compare=False, default=None)
    room: str = field(compare=False, default="")  # set when it came from a live voice call
    doc_id: str = field(compare=False, default="")  # screen_jobs/<id> for voice jobs: results go back there
    device: str = field(compare=False, default="phone")  # "phone" or "laptop"
    confirm_label: str = field(compare=False, default="")  # exact button approved on the laptop
    waiting_kind: str = field(compare=False, default="")  # "order", "action" (laptop, needs code) or "continue"
    steps: list = field(compare=False, default_factory=list)  # steps shown in the panels and app
    trail: list = field(compare=False, default_factory=list)  # every step of this task, for the History
    started: float = field(compare=False, default=0.0)  # epoch seconds, for the panels' timers
    result: str = field(compare=False, default="")
    approved: threading.Event = field(compare=False, default_factory=threading.Event)
    approval: bool | None = field(compare=False, default=None)
    waiting_order: str = field(compare=False, default="")
    allow: str = field(compare=False, default="")  # what "for this chat" and "always" would remember ("" = only a plain yes)
    ask_id: str = field(compare=False, default="")  # the question shown in the bubble on the laptop (its answer must match)
    heard: bool = field(compare=False, default=False)  # it came through the microphone, which hears the whole room
    stop: bool = field(compare=False, default=False)
    drop: bool = field(compare=False, default=False)  # "stop": this task ends now, the takeover stays on
    call_over: bool = field(compare=False, default=False)  # the call it came from has ended
    acts: list = field(compare=False, default_factory=list)  # live commands: what to do is already decided (no model)
    reply: object = field(compare=False, default=None)  # where the answer to a live command goes
    opened_in: str = field(compare=False, default="")
    silent: bool = field(compare=False, default=False)  # done and plain to see (a key, a page switch): no bubble about it
    typing_only: bool = field(compare=False, default=False)  # let into a private app without a fingerprint, to type
    adopt: dict = field(compare=False, default_factory=dict)  # laptop: a session to take up again (see _hello)

    @property
    def over(self) -> bool:
        return self.stop or self.drop


def _drop(job: Job) -> None:
    """Stop the current action immediately and wait for the next instruction."""
    if job.device != "laptop" or _live is None:
        _stop(job)
        return
    if job.result or not (job.goal or job.acts):
        return  # nothing is running
    job.drop = True
    job.approved.set()
    if _live.lap.path:
        _live.lap.path.send({"action": "halt"}, OUTAGE)
    else:
        LINK.send({"t": "cmd", "action": "halt", "id": uuid.uuid4().hex[:10], "session": _live.lap.session})
    _live.lap.changed.set()


_qs: dict[str, "queue.PriorityQueue[Job]"] = {"phone": queue.PriorityQueue(), "laptop": queue.PriorityQueue()}
_now: dict[str, Job | None] = {"phone": None, "laptop": None}  # one task at a time on each device, both at once
_counter = itertools.count()
_notify: Callable[[str, str | None, str], None] = lambda text, thread, why: None
_genai = None
_workers: list[threading.Thread] = []
_lock = threading.Lock()
_recent: list[Job] = []  # last finished jobs, for the phone's floating panel
_hold_room = ""  # the call whose screen session is open; its next instructions run in the same session
_room_q: "queue.Queue[Job]" = queue.Queue()
_jobs_watch = None


def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


def _duplicate(job: Job) -> str:
    """Why this job adds nothing ("take over" said twice, the same task sent again), else ""."""
    cur = _now[job.device]
    if job.acts:  # a live command is never "the same again": pressing Next twice means twice
        return ""
    if cur and not cur.stop:
        if not job.goal:
            busy = cur.goal and not cur.result
            return (f"Already on the {job.device} screen" + (f", doing: {cur.goal[:80]}" if busy else "")
                    + ". Don't start again; tell the user you're already on it and ask what to do next.")
        if not cur.result and _norm(job.goal) == _norm(cur.goal):
            return f"Already doing that on the {job.device}. Tell the user it's in progress."
    for j in list(_room_q.queue) + list(_live_q.queue) + list(_qs[job.device].queue):
        if j.device == job.device and not j.acts and _norm(j.goal) == _norm(job.goal):
            return "That task is already queued. Tell the user it's coming up."
    return ""


# What Viola did on each screen, newest last (for "undo that"): labels like "Typed 'hello' in Search".
_history: dict[str, list[str]] = {"phone": [], "laptop": []}


def _did(device: str, act: dict, label: str) -> None:
    if act.get("action") in ("wait", "scroll"):
        return
    extra = f" '{act['text'][:40]}'" if act.get("action") == "type" and act.get("text") else ""
    what = act.get("url") or act.get("path") or act.get("keys") or ""
    _history.setdefault(device, []).append(f"{label}{extra}{f' ({what[:60]})' if what else ''}")
    del _history[device][:-12]


def undo_goal(device: str, words: str = "") -> str:
    """The task for "undo that": the user's words plus what Viola did, newest first, and how to reverse it safely."""
    done = list(reversed(_history.get(device) or []))
    steps = "; ".join(f"{i + 1}) {s}" for i, s in enumerate(done[:8])) or "(nothing recorded: look at the screen)"
    return (f"UNDO what you just did on the {device}" + (f" (user request: {words.strip()})" if words.strip() else "")
            + f". Your recent actions, newest first: {steps}. Reverse only what the user requested (default: your last "
            "action, or the last group of actions for one task), newest first, on the CURRENT screen, then done "
            "saying what you undid. Typed text: clear that field (type empty text into it"
            + (", or key ctrl+z" if device == "laptop" else "") + "). Opened a page or app: back. Ticked, selected "
            "or toggled something: tap it again. Never send, delete, buy or submit anything to undo. Things that "
            "can't be undone (a message already sent, an order placed): don't try, say so in done.")


def _enqueue(job: Job) -> str:
    """Queue a screen job, or say why not (it duplicates the current or a queued one); "" when queued."""
    if job.goal.upper().startswith("UNDO"):  # "undo that": the goal carries what to reverse
        job.goal = undo_goal(job.device, job.goal[4:].lstrip(" :-"))
    if job.device == "laptop" and (said := _control(job.goal)):  # pause, continue: at once, not queued
        if job.doc_id:
            _tell(job, said, "done")
        return said
    with _lock:
        dup = _duplicate(job)
        if not dup:
            hold = job.device == "phone" and _hold_room and job.room == _hold_room
            (_live_q if job.device == "laptop" and live_laptop() else _room_q if hold else _qs[job.device]).put(job)
            cur = _now["laptop"]
            if job.acts and cur and cur.waiting_kind == "action":  # a new command instead of an answer means no
                cur.approval = None
                cur.approved.set()
    if dup:
        if job.doc_id:  # a call's job: the call hears it at once
            _tell(job, dup, "ready" if not job.goal else "done")
        return dup
    if not job.acts:
        _board()
    return ""


def _locked(app: str) -> bool:
    """Is this one of the see-only programs (terminal, editors, settings ...)? Only those need a yes before Viola works in them."""
    try:
        from laptop_screen import unlock_names
    except (ImportError, AttributeError, OSError):  # the brain runs on another system than the laptop: ask
        return True
    return bool(unlock_names(app))


def _board() -> None:
    """status/<space>/screen/board: the floating panel's task list (running, queued by priority, recently done)."""
    try:
        queued = sorted([*_qs["laptop"].queue, *_qs["phone"].queue])
        busy = [j for j in (_now["laptop"], _now["phone"]) if j]
        main = next((j for j in busy if j.goal and not j.result), busy[0] if busy else None)
        def row(j: Job, state: str) -> dict:
            return {"goal": ("[Laptop] " if j.device == "laptop" else "") + (j.goal[:80] or "On your screen, waiting"),
                    "label": short_label(j.goal) if j.goal else "Waiting for you", "state": state,
                    "device": j.device, "priority": "urgent" if j.rank[0] == 0 else "normal",
                    "started": j.started}
        rows = [row(j, "running") for j in busy]
        for j, r in zip(busy, rows):
            if j.result or not j.goal:  # waiting for another instruction
                r.update(label="Waiting for you", started=0)
        rows += [row(j, "queued") for j in list(_room_q.queue) + list(_live_q.queue)]
        rows += [row(j, "queued") for j in queued]
        rows += [row(j, "failed" if j.result.startswith(("The screen task failed", "Couldn't")) else "done")
                 for j in _recent[-3:][::-1]]
        cur = {"device": main.device, "goal": main.goal[:120], "steps": main.steps[-8:],
               "label": "Waiting for you" if main.result or not main.goal else short_label(main.goal),
               "started": 0 if main.result or not main.goal else main.started,
               "waiting": main.waiting_order[:120]} if main else {}
        _aside("board", lambda: _col().document("board").set({"tasks": rows, "current": cur, "at": firestore.SERVER_TIMESTAMP}))
    except Exception:  # noqa: BLE001
        pass


_last_board = [0.0]
_asides: dict[str, Callable] = {}
_aside_ready = threading.Event()


def _aside(key: str, write: Callable) -> None:
    """A write nobody waits for: the work and the answer go on, and only the newest one per key is written."""
    with _lock:
        _asides[key] = write
    _aside_ready.set()


def _write_asides() -> None:
    while True:
        _aside_ready.wait()
        _aside_ready.clear()
        with _lock:
            todo = list(_asides.values())
            _asides.clear()
        for write in todo:
            try:
                write()
            except Exception as e:  # noqa: BLE001
                print(f"[screen] side write failed: {str(e)[:100]}", flush=True)


threading.Thread(target=_write_asides, name="screen-asides", daemon=True).start()


def _progress(job: Job, step: str) -> None:
    """One more step done: the panels and the app's Tasks screen show it (board writes at most every 5 s)."""
    job.steps.append(step[:70])
    job.trail.append(step[:70])
    del job.steps[:-8]
    if time.time() - _last_board[0] > 5:
        _last_board[0] = time.time()
        threading.Thread(target=_board, daemon=True).start()


def setup(genai_client, notify: Callable[[str, str | None, str], None]) -> None:
    """Called once by viola_brain: the Gemini client (vision steps) and how to tell the user things in chat."""
    global _genai, _notify
    _genai, _notify = genai_client, notify
    if sync_paths.local():
        start_link()
        threading.Thread(target=brains.warm, daemon=True).start()
    elif sync_paths.enabled():
        start_link()
    with _lock:
        for device in () if _workers else ("laptop", "phone"):
            _workers.append(threading.Thread(target=_loop, args=(device,), name=f"screen-{device}", daemon=True))
            _workers[-1].start()
    if os.getenv("VIOLA_SCREEN_JOBS", "1") == "1" and not sync_paths.local():  # laptop tests set 0, so only the server takes calls' jobs
        _watch_jobs()
        if not sync_paths.enabled():
            start_link()
        CALLS.on_message = _from_call
        CALLS.start()


def start_link(port: int = screen_link.SERVER_PORT) -> None:
    """The laptop's direct line: what it says on connecting, and where the user goes while a takeover is live."""
    if sync_paths.for_laptop():
        sync_paths.brain(_hello, _keep_context)
        return
    LINK.on_hello, LINK.on_context, LINK.on_typed, LINK.on_answer = _hello, _keep_context, _typed, _bar_answer
    LINK.start(port)


# --- Voice jobs: the call (viola_agent) writes screen_jobs/<id>; this one worker claims and runs them ---------

def _jobs():
    return _me().collection("screen_jobs")


@firestore.transactional
def _claim(tx, ref) -> dict | None:
    snap = ref.get(transaction=tx)
    data = snap.to_dict() or {}
    if data.get("state") != "new":
        return None  # someone else took it
    tx.update(ref, {"state": "queued", "claimed": firestore.SERVER_TIMESTAMP})
    return data


def _claim_job(ref) -> dict | None:
    """The job's data if this worker got it (a transaction, so two brains can't both run it)."""
    return _claim(wa_tools.database().transaction(), ref)


def _take(ref) -> None:
    try:
        data = _claim_job(ref)
    except Exception as e:  # noqa: BLE001
        print(f"screen: couldn't claim {ref.id}: {e}", flush=True)
        return
    if not data:
        return
    at = data.get("at")
    if at and time.time() - at.timestamp() > STALE_JOB:
        ref.update({"state": "expired"})
        return
    job = Job(rank=(0 if data.get("urgent") else 1, next(_counter)), goal=(data.get("goal") or "").strip(),
              start_url=(data.get("link") or "").strip(), thread=data.get("room") or None,
              room=data.get("room") or "", doc_id=ref.id, device=data.get("device") or "phone")
    _enqueue(job)  # a duplicate is answered on the call (its doc gets the "already on it" line)


def _watch_jobs() -> None:
    global _jobs_watch
    if _jobs_watch is not None:
        return

    def on(_docs, changes, _t) -> None:
        for ch in changes:
            if ch.type.name == "ADDED":
                threading.Thread(target=_take, args=(ch.document.reference,), daemon=True).start()

    _jobs_watch = _jobs().where(filter=firestore.FieldFilter("state", "==", "new")).on_snapshot(on)


CALLS = screen_local.Server()  # the live calls on this server: commands and answers without Firestore
_spoken: set[str] = set()  # news a call has spoken (or kept for itself), by job id
FAILED = re.compile(r"^(?:\w+ screen task \".*?\": )?(?:the screen task failed|couldn't|i couldn't|stopped after|stopped without|stopped typing|"
                    r"the laptop (?:didn't|couldn't|stopped)|the phone (?:didn't|ended)|that didn't work|not done|not unlocked|approved, but|he said yes, but)", re.I | re.S)
NEEDS_HIM = ("order_check", "interrupted", "fingerprint")
WANTS_NEWS = re.compile(r"\b(?:notify|inform|ping|alert|message|tell|update) me\b.{0,30}\b(?:when|once|after|if)\b|let me know|when (?:it'?s|you'?re) done.{0,20}"
                        r"(?:tell|notify|ping)|mudinj\w* (?:sollu|message|notify)", re.I)
FINDS_OUT = re.compile(r"\b(?:find|search|compare|check|which|what|who|how|when|where|read|tell|summar\w+|look|list|price|cheapest|best|thedu|sollu|"
                       r"paaru|enna|evlo|yaaru|explain|describe|count)\b|\?", re.I)


def _why_tell(job: Job, text: str, kind: str) -> str:
    """Classify the update for the user's notification preferences."""
    if kind in NEEDS_HIM or "I need you for this" in text:
        return "question"
    if FAILED.search(text):
        return "failure"
    return "asked" if WANTS_NEWS.search(job.goal) else "done"


def _tell(job: Job, text: str, kind: str) -> None:
    """Route results and questions to a live call or chat. Notify only when input is needed."""
    why = _why_tell(job, text, kind)
    if RECORD["did"] and not job.doc_id:  # the installed app: the bar says it, History keeps it
        if job.goal and kind == "done":
            if job.device == "laptop" and not job.silent:
                _caption(re.sub(r'^\w+ screen task ".*?": ', "", text, flags=re.S))
            RECORD["did"](job, re.sub(r'^\w+ screen task ".*?": ', "", text, flags=re.S), why)
        elif job.device != "laptop":
            RECORD["did"](job, text, why)
        return
    if not job.doc_id:
        _notify(text, job.thread, why)
        return
    # The outcome is already visible and there is no question to answer.
    quiet = why == "done" and kind == "done" and not FINDS_OUT.search(job.goal)
    _spoken.discard(job.doc_id)
    news = {"state": kind, "say": text, "quiet": quiet, "said": False, "device": job.device, "room": job.room}
    ref = _jobs().document(job.doc_id)
    direct = CALLS.send(job.room, {"t": "upd", "id": job.doc_id, **news})
    if not direct:
        try:
            ref.set({**news, "updated": firestore.SERVER_TIMESTAMP}, merge=True)
        except Exception:  # noqa: BLE001
            _notify(text, job.thread, why)
            return
    if kind in ("ready", "fingerprint") or quiet:
        return

    def fallback() -> None:
        time.sleep(25)
        try:
            if job.doc_id not in _spoken and (direct or not (ref.get().to_dict() or {}).get("said")):
                _notify(text, job.thread, why)
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=fallback, daemon=True).start()


def _from_call(room: str, m: dict) -> None:
    """A line from a live call: a command to carry out now, a longer task, or a stop / yes / no."""
    kind, ident = m.get("t"), str(m.get("id") or "")
    if kind == "act":
        acts = [a for a in m.get("actions") or [] if isinstance(a, dict) and a.get("action")][:6]
        back = lambda out: CALLS.send(room, {"t": "res", "id": ident, **out})  # noqa: E731
        if not acts:
            back({"text": "No action given.", "speak": True})
            return
        _enqueue(Job(rank=(0, next(_counter)), goal=_in_words(acts), room=room, device="laptop", acts=acts, reply=back))
    elif kind == "job":
        x = m.get("job") or {}
        _enqueue(Job(rank=(0 if x.get("urgent") else 1, next(_counter)), goal=(x.get("goal") or "").strip(),
                     start_url=(x.get("link") or "").strip(), thread=room, room=room, doc_id=ident,
                     device="laptop" if x.get("device") == "laptop" else "phone"))
    elif kind == "set":
        x = m.get("set") or {}
        if x.get("said"):
            _spoken.add(ident)
        for job in [j for j in _now.values() if j and j.room == room]:
            job.call_over = job.call_over or bool(x.get("call_over"))
            if x.get("drop"):
                _drop(job)
            if x.get("stop") and (not ident or job.doc_id == ident or not job.doc_id):
                _stop(job)
            _relayed(job, x)
    elif kind == "gone":  # the call ended or dropped
        for job in [j for j in _now.values() if j and j.room == room]:
            job.call_over = True
    elif kind == "hello" and _live is not None:
        CALLS.send(room, {"t": "live", "device": "laptop"})


def _relayed(job: Job, x: dict) -> None:
    """An answer that was said on a call. It never counts for something final on the phone: there Yes has to be pressed."""
    if job.waiting_order and x.get("approval") in (True, False) and (job.device == "laptop" or job.waiting_kind == "continue"):
        job.approval = bool(x["approval"])
        job.approved.set()


def _clear_answer(job: Job) -> None:
    """A yes or no left from an earlier question must not count for the next one."""
    if not CALLS.has(job.room):
        _jobs().document(job.doc_id).set({"approval": firestore.DELETE_FIELD}, merge=True)


def _watch_job(job: Job):
    """Read stop and order approval signals from the voice job document."""
    if not job.doc_id:
        return None

    if CALLS.has(job.room):  # its call is on the direct line (_from_call)
        return None

    def on(docs, _c, _t) -> None:
        for d in docs:
            x = d.to_dict() or {}
            if x.get("stop") and not job.stop:
                _stop(job)
            job.call_over = job.call_over or bool(x.get("call_over"))
            _relayed(job, x)

    return _jobs().document(job.doc_id).on_snapshot(on)


def _over(room: str, doc: str) -> None:
    if not CALLS.send(room, {"t": "upd", "id": doc, "state": "ended", "session_over": True, "room": room}) and doc:
        _jobs().document(doc).set({"session_over": True}, merge=True)


def _unwatch(w) -> None:
    try:
        if w is not None:
            w.unsubscribe()
    except Exception:  # noqa: BLE001
        pass


# --- Chat tools ---------------------------------------------------------------------------------------------

def use_phone_screen(goal: str, start_link: str = "", urgent: bool = False, thread: str | None = None) -> str:
    """Do a task on the phone screen by tapping and typing, like a person: search and compare products (Flipkart,
    Amazon, Myntra...), check a page in an app, fill a simple form, or place a Cash-on-Delivery order (the user confirms
    the final order). Never payments, UPI, banking, passwords or OTPs. Runs one screen task at a time (urgent first);
    the result comes back as a chat message, so reply that it has started.

    Args:
        goal: The full task in clear English with every detail (product, size, budget, colour, which app).
            To undo what you just did there ("undo that", "athu venam, maathidu"), goal = "UNDO " + the user's words.
        start_link: Optional https link to open first, with filters in it for a specified budget, e.g.
            https://www.flipkart.com/search?q=black+running+shoes&p%5B%5D=facets.price_range.from%3DMin&p%5B%5D=facets.price_range.to%3D2000
        urgent: True only if the user said it's urgent or wants it now ahead of other screen tasks.
    """
    return phone_job(goal, start_link, urgent, thread)


NOTHING = "I saw nothing to do for that. If you meant me, please say it again."
_seen: dict = {}  # the phone's screen after the last step, for the names on it


def phone_words(now: str = "") -> str:
    """The names of the buttons on the phone's screen, so that they are heard right. Nothing long, no numbers. now: as the phone sent them."""
    if now:
        return f"On the screen: {now[:400]}."
    names = re.findall(r"^\d+ \[button\] ~?([A-Za-z][A-Za-z ]{1,22})$", str(_seen.get("screen") or ""), re.M) if time.time() - _seen.get("at", 0) < 600 else []
    return "On the screen: " + ", ".join(list(dict.fromkeys(names))[:24]) + "." if names else ""


def phone_answer(goal: str) -> bool:
    """A task is paused because the user touched the phone. "Continue" goes on with it; any other command ends it and is done next."""
    job = _now["phone"]
    if not job or job.waiting_kind != "continue":
        return False
    on = bool(re.fullmatch(r"(?:yes|yeah|ok|okay|continue|go on|carry on|resume|aama|seri|thodaru|ஆமா|சரி|தொடரு)(?: (?:please|continue|go on|pannu|பண்ணு))?", goal.lower().strip(" .!,")))
    job.approval = on
    job.approved.set()
    return on


def phone_pressed(ident: str, yes: bool) -> bool:
    """Yes or No was pressed for the phone's question: on the phone's card or in the bar on this PC. False when that question is over."""
    job = _now["phone"]
    if not job or not ident or job.ask_id != ident or job.approved.is_set():
        return False
    job.approval = bool(yes)
    job.approved.set()
    return True


_NEIN = r"(?:stop|cancel|no|nope|don'?t|leave|vend?aa?m|illa|niruthu|வேணாம்|வேண்டாம்|நிறுத்து|இல்லை)"
_OVER = re.compile(rf"(?:please |glide |viola )*{_NEIN}(?:[ ,.!]+(?:{_NEIN}|it|that|this|send|press|delete|post|please))*", re.I)


def phone_asks(said: str, spoken: bool) -> str | None:
    """Something was said or typed on the phone while its question is open: what to say to that, None when none is open or it is a new
    task. Words can say no; a yes has to be pressed, because the microphone hears everybody."""
    job = _now["phone"]
    if not job or job.waiting_kind not in ("action", "order"):
        return None
    if _OVER.fullmatch(said.strip(" .!,")):
        phone_pressed(job.ask_id, False)
        return "I didn't press it."
    if spoken or _YES.match(said) or _YES_MORE.match(said):
        return "Please press Yes or No. I don't take a spoken yes." if spoken else "Please press Yes or No."
    phone_pressed(job.ask_id, False)  # another task instead of an answer
    return None


def phone_busy() -> bool:
    """Is a task running or waiting on the phone?"""
    return bool(_now["phone"]) or not _qs["phone"].empty()


def phone_job(goal: str, start_link: str = "", urgent: bool = False, thread: str | None = None, heard: bool = False) -> str:
    """The same for Viola's own parts. heard: it was spoken to the phone, so it may also be a remark or talk in the room."""
    if (said := own_words("phone", goal, thread)) is not None:
        return said
    job = Job(rank=(0 if urgent else 1, next(_counter)), goal=goal.strip(), start_url=start_link.strip(), thread=thread, heard=heard)
    dup = _enqueue(job)
    if dup:
        return dup
    routines.heard("phone", thread, goal)
    ahead = _qs["phone"].qsize() - 1 + (1 if _now["phone"] else 0)
    return ("Started on the phone screen; the result will come as a message." if ahead == 0
            else f"Queued: {ahead} screen task(s) ahead of it; the result will come as a message.")


def use_laptop_screen(goal: str, start_link: str = "", urgent: bool = False, thread: str | None = None) -> str:
    """Do a task on the LAPTOP screen by clicking and typing like a person, or look at it: open a site, app or folder and
    find something, read or fill a page, compare things, prepare a mail or message (the user confirms anything that sends, posts,
    deletes, buys or submits). Never payments, passwords or OTPs.
    Use the live screen for questions like "which app am I in?" or "what is Claude Code doing?".
    The screen reader handles the Claude app, Claude Code, terminals and VS Code. Acting there or in system
    tools requires approval to unlock (answer with approve_screen_order).
    Sharing continues across tasks and calls until the user closes it. The same session remembers earlier tasks.
    For "take over and stay / live-la iru" without a task, use goal "".
    Keep the requested mode in the goal: "just watch" (observe), "show me where to click" (point only),
    "in the background" (leave the foreground window alone). "Pause" and "continue" are goals too.
    One task at a time (urgent first); the result comes back as a message, so reply that it has started.

    Args:
        goal: The full task in clear English with every detail (which site/app/folder, what to find or do).
            To undo what you just did there ("undo that", "athu venam, maathidu"), goal = "UNDO " + the user's words.
        start_link: Optional https link or folder path to open first.
        urgent: True only if the user said it's urgent.
    """
    link = start_link.strip()
    job = Job(rank=(0 if urgent else 1, next(_counter)), goal=goal.strip(), start_url=link if link.startswith("http") else "",
              thread=thread, device="laptop")
    if link and not link.startswith("http"):
        job.goal += f" (start by opening {link} with open_path)"
    return _enqueue(job) or "Started on the laptop screen; the result will come as a message."


def live_laptop(thread: str | None = None) -> bool:
    """A takeover is live on the laptop: the screen requests from any chat go to it."""
    return _live is not None and not (_now["laptop"] and _now["laptop"].stop)


def _asking() -> Job | None:
    """The task that waits for an answer: this PC's before the phone's, which has its own buttons for it."""
    return next((j for j in (_now["laptop"], _now["phone"]) if j and j.waiting_order), None)


# Live laptop screen text for chat messages and voice calls
# (viola_agent.py runs on the same server). Text only, kept until the takeover ends.
NOW_FILE = paths.data(".screen_now.json")
CONTEXT_CHARS = 1800


def _swap(new, old) -> None:
    """Put a finished file in the place of the old one. Windows refuses while somebody is just reading it: a moment later it works."""
    for again in range(10):
        try:
            return os.replace(new, old)
        except PermissionError:
            if again == 9:
                raise
            time.sleep(0.02)


def _keep_context(m: dict) -> str:
    """Summarise the screen without revealing unverified private content."""
    import wa_tools

    if _live is None or m.get("session") != _live.lap.session:
        return ""
    front = f"{m.get('app') or ''} {m.get('title') or ''}"
    private = wa_tools.PRIVATE_APPS.search(front) or wa_tools.PRIVATE.search(front)
    if private and not wa_tools.laptop_free() and not wa_tools.verified():
        text = "A private app is open on the screen (its contents are hidden until verification)."
    else:
        text = (m.get("screen") or "")[:CONTEXT_CHARS]
    if _live.earlier:
        text += "\nDone in this takeover: " + " | ".join(x[:160] for x in _live.earlier[-3:])
    if not sync_paths.local():  # the installed app never writes the screen's text to the disk
        tmp = NOW_FILE.with_suffix(".new")
        tmp.write_text(json.dumps({"at": time.time(), "text": text}), encoding="utf-8")
        os.chmod(tmp, 0o600)
        _swap(tmp, NOW_FILE)
    CALLS.send_all({"t": "ctx", "text": text[:CONTEXT_CHARS], "shot": None if private and not wa_tools.laptop_free() else m.get("shot")})
    return text


def context() -> str:
    """What is on the laptop screen at this moment, while a takeover is live; "" when none is."""
    if _live is None:
        return ""
    if _live.lap.path:
        got = _live.lap.path.context(2.5)
    else:
        got = LINK.ask({"t": "context", "session": _live.lap.session}, 2.5) if LINK.up else None
    return _keep_context(got) if got and got.get("screen") else "(Live, but the screen can't be read this second.)"


def waiting_for_answer() -> bool:
    """Check whether a screen task is waiting for an answer or verification."""
    return _asking() is not None


SCREENISH = re.compile(r"screen|window|\bapp\b|\btab|type|typing|click|tap|open|scroll|press|close|minimi|maximi|"
                       r"switch|notepad|chrome|edge|browser|terminal|vs ?code|claude|whatsapp|youtube|gmail|file|folder|"
                       r"looking at|this page|go back|search|select|copy|paste|delete|enter|play|pause|next|previous|"
                       r"\bpaaru\b|\bpaar\b|thiradu|\bmoodu\b", re.I)


def approve_screen_order(approved: bool, code: str = "") -> str:
    """Relay the answer to an order, a laptop action (send, delete, post, buy, submit... also needs the
    security code), or a pause for user activity (yes = carry on, no = stop).
    Call ONLY for a clear answer to that question.

    Args:
        approved: True only for a clear yes to that exact order or action.
        code: The security code, for laptop actions (exactly as provided). Leave empty to ask the phone for a
            fingerprint instead.
    """
    job = _asking()
    if not job:
        return "No order is waiting for the answer."
    if job.device == "phone" and job.waiting_kind != "continue":
        return "Not done: that question is answered with a press on Yes or No."
    if (approved and job.device == "laptop" and job.waiting_kind == "action" and not wa_tools.laptop_free()
            and not tools.check_code(code)):
        ok, why = wa_tools.verify_fingerprint(f"Laptop: {job.confirm_label or job.goal}"[:90]) if not code else (False, "")
        if not ok:
            return ("Not done: laptop actions require verification. " + (f"Fingerprint: {why} " if why else "")
                    + "Ask for the security code and call this again with code.")
    kind = job.waiting_kind
    job.approval = bool(approved)
    job.approved.set()
    if kind == "continue":
        return "Carrying on from what's on screen now." if approved else "Stopped; control returned to the user."
    if kind == "action":
        return "Doing it now." if approved else "Cancelled; not done."
    return "Placing the order (Cash on Delivery)." if approved else "Cancelled; the order was not placed."


def _ask_to_continue(job: Job, phone: "_Phone", what: str) -> bool:
    """Pause on user activity. Continue only when explicitly asked to."""
    if job.doc_id:
        _clear_answer(job)
    job.approval, job.waiting_kind = None, "continue"
    job.approved.clear()
    job.waiting_order = "continue?"
    _tell(job, f"PAUSED: {what or 'the user took control'} while you were doing: {job.goal}. "
               "Briefly ask whether to stop, continue or let the user take over.", "interrupted")
    waited = 0.0
    while not job.approved.wait(KEEPALIVE) and waited < 120:
        waited += KEEPALIVE
        phone.send({"action": "read", "note": "Paused: waiting for you"})
    job.waiting_order, job.waiting_kind = "", ""
    return job.approval is True and not job.stop


def stop_phone_screen() -> str:
    """Stop the screen task that's running now and give the screen back to the user."""
    routines.halt()
    job = next((j for j in (_now["phone"], _now["laptop"]) if j and j.goal and not j.result), _now["laptop"] or _now["phone"])
    if not job:
        return "No screen task is running."
    _stop(job)
    return "Stopped; control returned to the user." if job.device == "laptop" else "Stopping the screen task."


def _stop(job: Job) -> None:
    """Now, not after the step: the laptop drops what it is doing when "end" arrives."""
    job.stop = True
    job.approved.set()
    if _live is not None and job.device == "laptop":
        threading.Thread(target=_live.lap.end, args=("Stopped as asked.",), daemon=True).start()


def screen_status() -> str:
    """What the phone-screen agent is doing and what's queued."""
    busy = [f"on the {d}: {j.goal}" for d, j in _now.items() if j and j.goal and not j.result]
    now = f"Running {'; '.join(busy)}." if busy else "Nothing running."
    if _live is not None:
        line = "sync" if _live.lap.path else "direct line" if LINK.up else "slow line, reconnecting"
        now += (f" The laptop takeover is live ({_live.mode} mode{', paused' if _live.paused else ''}; "
                f"{line}).")
    return f"{now} Queued: {sum(q.qsize() for q in _qs.values()) + _live_q.qsize()}."


# --- Phone round trips --------------------------------------------------------------------------------------

def _col(device: str = "phone"):
    return _me().collection("laptop_screen" if device == "laptop" else "screen")


class _Phone:
    """cmd/state documents with a snapshot listener, so each step waits only as long as the phone takes."""

    def __init__(self, session: str, device: str = "phone") -> None:
        self.session = session
        self.latest: dict = {}
        self.changed = threading.Event()
        self.path = None
        self.where = device
        if sync_paths.for_laptop() if device == "laptop" else sync_paths.enabled():
            self.path = sync_paths.Screen(sync_paths.endpoint(hub=True), device, session, self._state)
            return
        self.col = _col(device)
        self.watch = self.col.document("state").on_snapshot(self._on)

    def _state(self, s: dict) -> None:
        """User activity can arrive between full phone captures."""
        if s.get("partial"):
            self.latest = {**self.latest, **{k: s[k] for k in ("user_seq", "user_activity") if k in s}}
        else:
            self.latest = s
            if s.get("screen"):
                _seen.update(screen=s["screen"], at=time.time())
        self.changed.set()

    def _on(self, docs, _changes, _t) -> None:
        for d in docs:
            s = d.to_dict() or {}
            if s.get("session") == self.session:  # states left over from an older task are ignored
                self.latest = s
                self.changed.set()

    def wait_for(self, pred, timeout: float) -> dict | None:
        end = time.time() + timeout
        while time.time() < end:
            if pred(self.latest):
                return self.latest
            self.changed.clear()
            self.changed.wait(min(1.0, max(0.05, end - time.time())))
        return self.latest if pred(self.latest) else None

    def send(self, action: dict, timeout: float = STEP_TIMEOUT) -> dict | None:
        if no := stay.refuse(action):
            return {**(self.latest or {}), "error": no}
        before = self.latest or {}
        if not before.get("asks") and (what := risk.old_phone(action, str(before.get("screen") or ""), str(before.get("pkg") or ""))):
            raise Declined(OLD_PHONE.format(what[:60]))
        got = self._send(action, timeout)
        if got and got.get("needs_yes"):
            got = self._asked(action, before, got, timeout)
        stay.seen(str((got or {}).get("pkg") or ""))
        return got

    def _asked(self, action: dict, before: dict, got: dict, timeout: float) -> dict | None:
        """The phone refused this step until the user says yes: ask, and only after a pressed Yes send the very same step again with the
        phone's number for that question. The phone checks once more that it is the same button on the same screen."""
        need, job = got["needs_yes"], _now[self.where]
        ident, name = str(need.get("id") or ""), str(need.get("label") or "")[:80]
        if job is None or not ident:
            raise Declined(f"Not done: \u201c{name}\u201d needs your yes.")
        seq = got.get("user_seq") or 0
        job.approval = None
        job.approved.clear()
        job.ask_id, job.confirm_label = ident, name
        job.waiting_kind, job.waiting_order = "order" if need.get("kind") == "order" else "action", name or "this"
        if job.stop:
            job.approved.set()
        text = str(need.get("text") or f"Shall I press \u201c{name}\u201d?")
        live = _live
        if live is not None and LINK:  # Glide is on this PC as well: the same question in its bar
            LINK.send({"t": "ask", "session": getattr(live.lap, "session", ""), "id": ident, "kind": job.waiting_kind, "label": name, "device": "phone",
                       "text": "On your phone: " + text[:280]})
        _board()
        _tell(job, f"Waiting for your Yes or No on the phone. {text}", "order_check")
        until, gone = time.time() + APPROVAL_WAIT, False
        try:
            state = self._send({"action": "read", "ask": ident, "note": "Paused: waiting for you"}, timeout)
            last = time.time()
            while not job.approved.wait(0.5) and time.time() < until:
                if (self.latest or {}).get("state") == "ended" or ((self.latest or {}).get("user_seq") or 0) > seq:
                    gone = True
                    break
                if time.time() - last > KEEPALIVE / 3:
                    state, last = self._send({"action": "read", "ask": ident, "note": "Paused: waiting for you"}, timeout), time.time()
                    if state and state.get("asks") and not state.get("asking") and not job.approved.is_set():
                        gone = True  # the phone shows another screen now, so the question no longer fits
                        break
            yes = job.approval is True and not job.stop and not gone
        finally:
            job.waiting_order, job.waiting_kind, job.ask_id = "", "", ""
            if live is not None and LINK:
                LINK.send({"t": "unask", "id": ident})
            _board()
        if job.stop:
            raise Declined("Stopped as asked.")
        if not yes:
            why = ("the screen changed before you answered" if gone else "you said no" if job.approval is False else "nobody answered in 5 minutes")
            if (self.latest or {}).get("state") != "ended":
                self._send({"action": "read"}, timeout)  # takes the question off the phone
            raise Declined(f"Not done: {why}, so I didn't press \u201c{name}\u201d.")
        now = self._send({"action": "read"}, timeout) or {}
        again = _same_step(action, str(before.get("screen") or ""), str(now.get("screen") or ""))
        if again is None:
            return {**now, "error": f"The screen changed after the user's yes, so \u201c{name}\u201d was not pressed."}
        got = self._send({**again, "approved": ident}, timeout)
        if got and got.get("needs_yes"):
            got = {**got, "error": f"The screen changed after the user's yes, so \u201c{name}\u201d was not pressed."}
        return got

    def _send(self, action: dict, timeout: float) -> dict | None:
        if self.path:
            cid = self.path.send(action, timeout)
        else:
            cid = uuid.uuid4().hex[:10]
            self.col.document("cmd").set({**action, "id": cid, "session": self.session, "at": firestore.SERVER_TIMESTAMP})
        got = self.wait_for(lambda s: s.get("cmd_id") == cid or s.get("state") == "ended", timeout)
        if got is None and not self.path and action.get("action") not in ("read", "end"):
            # Not answered in time: put a harmless read in its place, so a phone that gets it late (a network gap) finds
            # a read, never this tap or text. (Over sync every command carries its own expiry.)
            try:
                self.col.document("cmd").set({"action": "read", "id": uuid.uuid4().hex[:10], "session": self.session,
                                              "at": firestore.SERVER_TIMESTAMP})
            except Exception as e:  # noqa: BLE001
                print(f"[phone] couldn't replace the unanswered {action.get('action')}: {e}", flush=True)
        return got

    def close(self) -> None:
        if self.path:
            self.path.close()
            return
        try:
            self.watch.unsubscribe()
        except Exception:  # noqa: BLE001
            pass


class Declined(RuntimeError):
    """The user didn't say yes to something final. The task ends with these words; nothing was pressed."""


def _same_step(action: dict, before: str, now: str) -> dict | None:
    """The same step on the screen of this moment, where the numbers may have moved. None when its button isn't there any more, or twice."""
    out = dict(action)
    for key in ("n", "to") if action.get("action") == "drag" else ("n",):
        if action.get(key) is None:
            continue
        name = _label(before, action[key])
        if name and _label(now, action[key]) == name:
            continue
        found = [ln.split(" ", 1)[0] for ln in now.splitlines() if name and ln.split(" ", 1)[-1].strip() == name and ln[:1].isdigit()]
        if len(found) != 1:
            return None
        out[key] = int(found[0])
    return out


# --- The loop -----------------------------------------------------------------------------------------------

def _loop(device: str) -> None:
    """One per device: a task on the phone never waits for one on the laptop."""
    while True:
        job = _qs[device].get()
        _now[device] = job
        job.started = job.started or time.time()
        _board()
        try:
            (_run_laptop if device == "laptop" else _run_phone)(job)
        except Exception as e:  # noqa: BLE001
            print(f"[screen] {device} task failed: {type(e).__name__}: {str(e)[:200]}", flush=True)
            failed = _now[device] or job
            if not failed.result:
                none = str(e).startswith("no model answered")  # the provider's own words are for the log
                _finish(failed, _why_not([(x,) for x in brains.chain("fast")]) if none else str(e) if isinstance(e, Unanswered) else f"The screen task failed: {str(e)[:150]}")
        finally:
            _now[device] = None
            if device == "phone":
                _release_hold()
            _board()


def _release_hold() -> None:
    """The screen session is over: instructions that came in for it meanwhile wait in the main queue."""
    global _hold_room
    with _lock:
        _hold_room = ""
        while not _room_q.empty():
            _qs["phone"].put(_room_q.get_nowait())


def _finish(job: Job, result: str) -> None:
    job.result = result
    if job.goal:
        _recent.append(job)
        del _recent[:-5]
    _tell(job, f"{'Laptop' if job.device == 'laptop' else 'Phone'} screen task \"{job.goal[:80]}\": {result}", "done")
    if job.goal:  # deliver the answer before saving the result and task list
        line = f"{job.device.title()} screen task \"{job.goal}\": {result}"
        _aside(f"memory {next(_counter)}", lambda: memory.log_interaction("screen", line))
    _board()


def _next_in_room(job: Job, phone: "_Phone") -> Job | None:
    """Hold the screen for the next instruction on the same call (keeps the device's session alive)."""
    end, last = time.time() + HOLD, time.time()
    while time.time() < end and not job.stop:
        try:
            return _room_q.get(timeout=2)
        except queue.Empty:
            pass
        if phone.latest.get("state") == "ended" or not _qs["phone"].empty():
            return None  # session ended or another task is waiting
        if time.time() - last > KEEPALIVE:
            phone.send({"action": "read", "note": "Waiting for your next instruction"})
            last = time.time()
    return None


_last_screen: dict = {}


def compact(screen_text: str, max_lines: int = 70, max_chars: int = 3000) -> str:
    """Fewer tokens per step (Groq allows 8K tokens/minute per model): no repeated words inside a label, no
    empty or duplicate lines, labels cut to 70 characters, at most 70 lines / 3,000 characters."""
    out, seen, size = [], set(), 0
    for ln in screen_text.splitlines():
        num, _, rest = ln.partition(" ")
        role, _, label = rest.partition("]") if rest.startswith("[") else ("", "", rest)
        words = label.split()
        half = len(words) // 2
        if half and words[:half] == words[half:2 * half]:  # "Steam Steam" (text + description)
            words = words[:half] + words[2 * half:]
        label = " ".join(words)[:70]
        if (not label and role not in ("[field", "[list")) or (label and label in seen):
            continue
        seen.add(label)
        line = f"{num} {role}] {label}".rstrip() if role else f"{num} {label}"
        if len(out) >= max_lines or size + len(line) > max_chars:
            out.append("(more below: scroll)")
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


def _decide(goal: str, past: list[str], screen: dict) -> dict:
    lines = compact(screen.get("screen") or "")
    err = _explain(screen.get("error"))
    stuck = (len(past) >= 3 and len({x.split(" ->")[0] for x in past[-3:]}) < 3
             and screen.get("screen") == _last_screen.get("s"))
    _last_screen["s"] = screen.get("screen")
    user = (("NOTE: your recent actions repeat without progress. Try another way (a deep link with filters, back, "
             "or finish with what you can already see).\n" if stuck else "") +
            f"Goal: {goal}\nSteps already DONE (each worked unless marked FAILED; never repeat one, go on to the "
            "next part of the goal or finish):\n" + ("\n".join(past[-8:]) or "(none)") +
            (f"\nLast action FAILED: {err}" if err else "") + app_notes.on_phone(screen.get("pkg")) + ("\n" + my_notes.line(screen).strip()).rstrip() + f"\nScreen ({screen.get('pkg') or '?'}):\n{lines}" +
            ("\nThe picture shows this screen now." if screen.get("looked") else "") +
            (screen_plan.HEARD.replace("GOAL", goal[:200]) if screen.get("heard") else ""))
    see = screen.get("looked") or screen_plan.numbered(screen.get("screen") or "") < 5
    act = _ask_model(user, screen.get("shot") if see else None, stuck or bool(err), EDIT_PROMPT if screen.get("pkg") in app_notes.PHONE else PROMPT)
    return act


def _ask_model(user: str, shot: str | None, tough: bool, system: str = PROMPT) -> dict:
    """One phone step from whichever model has a key: the fast one, or the smarter one when it is stuck."""
    job = _now["phone"]
    if job and outside.mine(job.goal):
        text = outside.ask(PROMPT, user, [shot] if shot else [])
        return _normal(json.loads(text))
    much = tough or bool(job and screen_plan.big(job.goal, {}))
    fast, smart = brains.chain("fast", much), brains.chain("smart", much)
    order = [(x, True) for x in smart] + [(x, False) for x in fast] if tough else [(x, False) for x in fast] + [(x, True) for x in smart]
    if not tough and not brains.rich(much):  # free keys: whichever answers soonest; the others help when its limit is used up
        order = sorted(order[:len(fast)], key=lambda x: brains.pace(x[0])) + order[len(fast):]
    if shot:
        order = [x for x in order if brains.sees(x[0])] or order
    last, until = "no key that works", time.time() + 32
    for _round in range(4):
        soonest = 99.0
        for spec, clever in order:
            if wait := brains.wait_for(spec):
                soonest = min(soonest, wait)
                continue
            try:
                text = brains.ask(spec, system, user, [shot] if shot and brains.sees(spec) else [], smart=clever, timeout=25.0 if clever else 12.0)
                act = _normal(json.loads(text[text.find("{"):text.rfind("}") + 1] or "{}"))
                if act.get("action") or act.get("actions"):
                    return act
                last = f"{spec}: no step in the answer"
            except brains.Refused as e:
                last = f"{spec}: {str(e)[:120]}"
                soonest = min(soonest, brains.wait_for(spec) or 99.0)
            except ValueError:
                last = f"{spec}: not JSON"
        if time.time() + soonest > until or job and job.stop:
            break
        if job and soonest > 2:
            _progress(job, "Waiting for the AI")
        for _ in range(int(soonest * 5) + 1):
            if job and job.stop:
                break
            time.sleep(0.2)
    print(f"[phone] no model answered: {last[:300]}", flush=True)
    raise Unanswered(_why_not(order))


class Unanswered(RuntimeError):
    """No AI answered; the text says why and what to do, in the user's words."""


def _why_not(order: list) -> str:
    """What to tell the user when no AI answered."""
    rest = [w for w in (brains.wait_for(x[0]) for x in order) if w > 0]
    soon = min(rest, default=300)
    again = f"Try again in {max(5, round(soon))} seconds." if soon < 90 else f"Try again in about {round(soon / 60)} minutes."
    names = {x[0].partition(":")[0] for x in order}
    if not names & {"gemini", "openai", "anthropic", "openrouter"}:
        again += " A free Gemini key as well (Viola on your PC, Settings) helps: then there is always one that is free."
    return f"No AI is free just now: the free limit {'for this minute' if soon < 90 else 'for today'} is used up. {again}"


BATCHABLE = ("tap", "type", "scroll", "back", "set")
PHONE_BATCH = max(1, min(3, int(os.getenv("VIOLA_PHONE_BATCH", "3") or 3)))  # 1: one step per model call, no instant
PHONE_INSTANT = ("scroll", "back", "undo", "redo", "open_url")  # typing needs its field tapped first on a phone


def _normal(act):
    """A finish the models sometimes write as {"done": "the answer"} (or "answer"/"result") instead of
    {"action": "done", "summary": ...}: a finish, not an invalid step ."""
    if isinstance(act, list):  # a bare list of steps instead of {"actions": [...]} 
        steps = [a for a in act if isinstance(a, dict)]
        return {"actions": steps} if steps and len(steps) == len(act) else {}
    if not isinstance(act, dict):
        return {}  # nothing usable: an invalid step, never a crash
    if act.get("action") or act.get("actions"):
        return act
    if act.get("summary"):
        return {**act, "action": "done"}
    for key in ("done", "answer", "result"):
        v = act.get(key)
        if isinstance(v, str) and len(v.strip()) > 3 and v.strip().lower() not in ("true", "false", "yes", "no"):
            return {**act, "action": "done", "summary": v.strip()}
    return act


NO_FIELD = ("No text box is selected: type into a [field] by its number from the screen list; if no text box is open, "
            "tap the search box or search icon first. Never ask the user for element numbers.")


def _explain(err):
    """The phone's own words, reworded where they would mislead the model: "give the field's number" made it ask
    for a number ."""
    return NO_FIELD if isinstance(err, str) and re.match(r"(?:His|The|Your) cursor isn't in a field", err) else err


def _label(screen_text: str, n) -> str:
    """What element n is called on a phone screen ("7 [button] Search" -> "[button] Search"); "" when it isn't there."""
    head = f"{n} ["
    return next((ln[len(str(n)) + 1:].strip() for ln in (screen_text or "").splitlines() if ln.startswith(head)), "")


DID = {"tap": "Done, tapped it.", "scroll": "Done, scrolled.", "back": "Done, went back.", "type": "Done, typed it.", "undo": "Undone.",
       "redo": "Done, it is back.", "drag": "Done, moved it.", "open_app": "Done, {app} is open.", "open_url": "Done, it is open."}


_OPENS = re.compile(r"(?:open|show|go to|switch to) ")


def _same_page(before: str, state: dict, phone: _Phone) -> bool:
    """Is the screen still what it was before the press, a moment later too? (Clocks and counters don't count.)"""
    still = lambda screen: re.sub(r"\d", "", screen or "") == re.sub(r"\d", "", before)  # noqa: E731
    if not still(state.get("screen")):
        return False
    time.sleep(0.5)
    return still((phone.send({"action": "read"}) or {}).get("screen"))


def _was_all(goal: str, act: dict) -> bool:
    """Was this one step the whole of a short instruction? "Open Clock" yes, "open the clock timer" not yet."""
    if act.get("action") != "open_app":
        return True
    left = set(re.findall(r"\w+", goal.lower())) - set(re.findall(r"\w+", str(act.get("app") or "").lower()))
    return left <= {"open", "please", "the", "my", "app", "up", "now", "on", "phone", "start", "launch"}


def _still_valid(act: dict, decided_on: str, decided_pkg: str, state: dict) -> bool:
    """A later action from the same decision runs only if nothing went wrong and its element is still the one the model
    saw: the same app in front and the same name at that number (numbers move when a tap changes the page)."""
    if act.get("action") not in BATCHABLE or state.get("error") or state.get("state") == "ended":
        return False
    if (state.get("pkg") or "") != decided_pkg:
        return False
    n = act.get("n")
    if n in (None, 0, "0"):
        return act.get("action") in ("scroll", "back") or (act.get("action") == "type" and n is not None)
    seen = _label(decided_on, n)
    now = _label(state.get("screen") or "", n)
    if act.get("action") == "set":  # the same slider; its number may have moved
        seen, now = (re.sub(r" at -?\d+$", "", x or "") for x in (seen, now))
    return bool(seen) and seen == now


def _decide_by_sight(goal: str, past: list[str], shot_b64: str) -> dict:
    """The screen has no readable text (a game-like or image-only UI): a model that sees looks at the screenshot."""
    if not any(brains.sees(x) for x in brains.chain("fast") + brains.chain("smart")):
        return {"action": "ask", "question": "This screen is only a picture and the key in use has no model that sees. Add a key that does, or open another screen."}
    return _ask_model(f"Goal: {goal}\nSteps so far:\n" + ("\n".join(past[-8:]) or "(none)") +
                      "\nThis screen is only a picture, so there are no element numbers. Tap by position instead: "
                      '{"action":"tap","x":500,"y":250,"label":"what is there"}, x and y from 0 to 1000 across and down the '
                      "picture. Or scroll, back, open_app, open_url, wait, done or ask. Reply with JSON only.", shot_b64, True)


def _start_phone(sid: str, url: str, phone: _Phone) -> str | None:
    """Ask the phone to hand over the screen and open the first link while it starts (one round trip instead of
    two). Waits on live listeners, not polling. None once the phone is ready; otherwise why not."""
    failed: dict = {}
    url = "" if stay.where("phone") else url
    job = _now["phone"]
    fields = {"action": "screen_start", "session": sid, "url": url, "state": "pending",
              "goal": job.goal[:120] if job else "", "room": job.room if job else ""}

    def on_cmd(docs, _c, _t) -> None:
        for d in docs:
            s = d.to_dict() or {}
            if s.get("state") == "failed":
                failed["error"] = s.get("error") or "the phone refused"
                phone.changed.set()

    if phone.path:
        phone.path.start(wa_tools.commands().device, fields)
        state = phone.wait_for(lambda s: s.get("state") in ("ready", "ended", "failed"), 25)
        if state and state.get("state") == "failed":
            failed["error"] = state.get("error") or "the phone refused"
    else:
        ref = wa_tools.commands().add({**fields, "at": firestore.SERVER_TIMESTAMP})[1]
        watch = ref.on_snapshot(on_cmd)
        try:
            state = phone.wait_for(lambda s: s.get("state") in ("ready", "ended") or "error" in failed, 25)
        finally:
            watch.unsubscribe()
    if "error" in failed:
        return f"Couldn't: {failed['error']}"
    if not state:
        return "The phone didn't answer. Wake it up and open Viola on it, then ask again."
    if state.get("state") == "ended":
        return f"The phone didn't hand over the screen: {state.get('reason')}"
    return None


def _private_gate(job: Job) -> str:
    """WhatsApp, Instagram, mail...: "" once verified (asks the phone for a fingerprint, after notifying the user),
    else why not. Every job that becomes current passes here: new sessions and follow-ups in a held one."""
    if job.device == "laptop" and wa_tools.laptop_free():
        return ""
    if job.goal.startswith("UNDO") or not wa_tools.PRIVATE.search(f"{job.goal} {job.start_url}") or wa_tools.verified():
        return ""
    if wa_tools.routine(job.goal) and not job.start_url:
        return ""  # typing in an open app only, entering a private app still requires _front_gate
    _tell(job, f"Before '{short_label(job.goal)}', touch the fingerprint sensor on your phone.", "fingerprint")
    job.steps.append("Waiting for your fingerprint")
    _board()
    return wa_tools.ensure_verified(f"{job.device.capitalize()}: {short_label(job.goal)}")


def _front_gate(job: Job, front: str) -> str:
    """The screen shows a private app (even if the goal didn't name it, e.g. "what's on my screen" with WhatsApp
    open): "" once verified (fingerprint), else why Viola stopped."""
    if job.device == "laptop" and wa_tools.laptop_free():
        return ""
    app = front.split(" ", 1)[0]
    job.typing_only = False
    if app == "com.instagram.basel":  # Edits, Meta's video editor: no messages in it
        return ""
    if not job.opened_in:
        job.opened_in = app  # app already open when the task began
    if job.goal.startswith("UNDO") or not (wa_tools.PRIVATE_APPS.search(front) or wa_tools.PRIVATE.search(front)):
        return ""
    if wa_tools.verified():
        return ""
    if wa_tools.routine(job.goal) and app == job.opened_in:
        job.typing_only = True  # anything else than typing there asks first (_only_typing)
        return ""
    _tell(job, "A private app is open. Touch the fingerprint sensor on your phone.", "fingerprint")
    if why := wa_tools.ensure_verified(f"{job.device.capitalize()}: read a private app"):
        return f"Stopped without reading it: a private app is on the screen. {why}"
    return ""


def _only_typing(job: Job, act: dict, screen: str) -> str:
    """Check presses in a private app even if typing there needed no fingerprint."""
    if not job.typing_only or act.get("action") in ("type", "undo", "redo", "scroll", "wait"):
        return ""
    if act.get("action") == "tap" and re.search(rf"^{act.get('n')} \[field", screen or "", re.M):
        return ""  # only puts the cursor there
    if not wa_tools.verified():
        _tell(job, "To press that button, touch the fingerprint sensor on your phone.", "fingerprint")
        if why := wa_tools.ensure_verified(f"{job.device.capitalize()}: press something in a private app"):
            return f"Typed only, nothing was pressed: {why}"
    job.typing_only = False
    return ""


# --- The laptop: one live session (see -> decide -> act -> check), until the user stops it ---------------------------------

LINK = screen_link.pair()[0] if sync_paths.local() else None if sync_paths.for_laptop() else screen_link.Server()
STATE_FILE = paths.data(".screen_live.json")  # to go on after a restart of the brain
NAMED = {"terminal": r"\b(?:terminal|powershell|cmd|command prompt|claude code|codex)\b", "vscode": r"\b(?:vs ?code|visual studio code)\b",
         "claude": r"\bclaude\b"}  # names used in unlock requests
OUTAGE = 300.0  # a step waits this long for the laptop to come back before it is given up
DECISIONS, ACTIONS = 80, 200  # limits for one task: a long edit in a big app is many small steps
PAUSE = re.compile(r"^\W*(pause|hold on|wait|one (?:minute|second)|konjam (?:iru|wait)|oru nimisham)(?: pannu)?\W*$", re.I)
RESUME = re.compile(r"^\W*(resume|continue|carry on|go on|thodaru)(?: pannu)?\W*$", re.I)
def typing_time(act: dict) -> float:
    """How long a slow step may take: typing at a chosen speed with the wait for the field, a script in Blender; else 0."""
    if act.get("action") == "script":
        return 620.0
    try:
        return 50 + (len(str(act.get("text") or "")) or 1500 * bool(act.get("text_of"))) * 12 / min(max(float(act["wpm"]), 5), 1000) if act.get("wpm") else 0.0
    except (TypeError, ValueError):
        return 0.0


CHANGES = ("tap", "click_at", "write", "key", "drag_at", "draw", "drag", "scroll", "back", "tabs")  # should be visible afterwards
POINTS = ("click_at", "drag_at", "draw", "zoom")  # aimed at a spot in the picture: only right while the picture still is
STILL = ("click_at", "drag_at", "draw", "key", "type", "write", "set")  # these change what they are aimed at, not where things are
OPENS = ("open_url", "open_path", "open_app", "window", "tabs", "back")  # another window or page is expected


class _Laptop(_Phone):
    """Commands to the laptop and what it shows, over the direct line first. Each command has one id on both ways and
    the laptop runs an id once, so sending it again after a lost connection can't do anything twice."""

    def __init__(self, session: str) -> None:
        super().__init__(session, "laptop")
        self.lost = False  # the helper on the laptop restarted: the session has to be started again
        self.trips: list[float] = []
        if not self.path:
            LINK.listen(session, self._state)

    def _state(self, s: dict) -> None:
        if s.get("partial"):
            self.latest = {**self.latest, **{k: s[k] for k in ("user_seq", "user_activity") if k in s}}
        elif s.get("state") == "ended":
            self.latest = {**self.latest, "state": "ended", "reason": s.get("reason")}
        elif self.latest.get("state") != "ended" and (s.get("captured") or 0) >= (self.latest.get("captured") or 0):
            self.latest = s
            if s.get("late") and s.get("shot") and (wa_tools.laptop_free() or not wa_tools.PRIVATE.search(f"{s.get('pkg')} {(s.get('screen') or '')[:160]}")):
                if self.path:
                    _keep_context({**s, "app": s.get("pkg"), "title": (s.get("screen") or "")[:160]})
                else:
                    CALLS.send_all({"t": "ctx", "text": "", "shot": s["shot"]})  # the voice model sees what came of it
        self.changed.set()

    def _on(self, docs, _changes, _t) -> None:
        for d in docs:
            s = d.to_dict() or {}
            if s.get("session") == self.session and s.get("state") != "starting":
                self._state(s)

    def send(self, action: dict, timeout: float = STEP_TIMEOUT, stopped: Callable[[], bool] = lambda: False) -> dict | None:
        cid, began = uuid.uuid4().hex[:10], time.time()
        timeout = max(timeout, typing_time(action))
        msg = {**action, "id": cid, "session": self.session}
        if "fid" not in msg and self.latest.get("fid") is not None:
            msg["fid"] = self.latest["fid"]
        if self.path:
            if stopped() or self.lost:
                return None
            self.path.send(msg, timeout)
            retried = False
            while not stopped() and not self.lost:
                left = timeout - (time.time() - began)
                state = self.wait_for(lambda s: s.get("cmd_id") == cid or s.get("state") == "ended", min(1, left))
                if state:
                    self.trips.append(time.time() - began)
                    return state
                if left <= 0:
                    break
                if not retried and left <= timeout / 2:
                    self.path.send({"action": "retry", "retry_id": cid}, left)
                    retried = True
            return None
        drops, direct, stored, asked = LINK.drops, LINK.send({"t": "cmd", **msg}), False, began
        while True:
            state = self.wait_for(lambda s: s.get("cmd_id") == cid or s.get("state") == "ended", 1.5 if direct else 0.5)
            if state:
                self.trips.append(time.time() - began)
                return state
            now = time.time()
            if stopped() or self.lost or now - began > OUTAGE:
                return None
            if LINK.up and (not direct or LINK.drops != drops):  # the line came back: ask for the answer again
                drops, direct, asked = LINK.drops, LINK.send({"t": "cmd", **msg}), now
            elif not LINK.up and not stored and now - began > 2:
                stored = True
                try:
                    self.col.document("cmd").set({**msg, "at": firestore.SERVER_TIMESTAMP})
                except Exception as e:  # noqa: BLE001
                    print(f"[screen] fallback failed: {type(e).__name__}", flush=True)
            if direct and LINK.up and now - asked > timeout:
                return None

    def say(self, text: str, idle: bool = False, call: bool = False) -> None:
        """Update the takeover bar with task activity and call status."""
        msg = {"action": "say", "note": text, "idle": idle, "call": call, "id": uuid.uuid4().hex[:10], "session": self.session}
        if self.path:
            self.path.send(msg)
        elif not LINK.send({"t": "cmd", **msg}) and idle:
            self.col.document("cmd").set({**msg, "at": firestore.SERVER_TIMESTAMP})

    def end(self, text: str) -> None:
        if self.latest.get("state") == "ended":
            return
        msg = {"action": "end", "text": text, "id": uuid.uuid4().hex[:10], "session": self.session}
        if self.path:
            self.path.send(msg, OUTAGE)
            self.wait_for(lambda s: s.get("state") == "ended", 3)
            return
        LINK.send({"t": "cmd", **msg})
        if not self.wait_for(lambda s: s.get("state") == "ended", 3):
            self.col.document("cmd").set({**msg, "at": firestore.SERVER_TIMESTAMP})

    def close(self) -> None:
        if not self.path:
            LINK.unlisten(self.session)
        super().close()


@dataclass
class _Live:
    """The takeover that is on: what was asked in it, so "now do the same there" makes sense."""
    lap: _Laptop
    earlier: list = field(default_factory=list)
    docs: dict = field(default_factory=dict)  # call -> its last screen_jobs document, told when the session is over
    mode: str = "drive"
    paused: bool = False
    waiting: int = 0  # tasks in the queue that were already looked at


_live: _Live | None = None
_live_q: "queue.Queue[Job]" = queue.Queue()


def _save(job: Job | None, past: list[str] = (), undone: bool = False) -> None:
    """What a restarted brain needs to go on. undone: the task isn't finished."""
    try:
        if _live is None:
            STATE_FILE.unlink(missing_ok=True)
            return
        tmp = STATE_FILE.with_suffix(".new")  # written beside it and swapped in: never half a file
        tmp.write_text(json.dumps({
            "session": _live.lap.session, "earlier": _live.earlier[-6:], "mode": _live.mode, "docs": _live.docs,
            "job": {"goal": job.goal, "thread": job.thread, "room": job.room, "doc_id": job.doc_id} if job else {},
            "past": list(past)[-10:], "undone": undone, "at": time.time()}), encoding="utf-8")
        os.chmod(tmp, 0o600)
        _swap(tmp, STATE_FILE)
    except OSError:
        pass


def _hello(m: dict) -> None:
    """The laptop (re)connected. Its session is the live one: nothing to do, waiting steps go on by themselves. The
    brain restarted: take the session up again. The laptop's helper restarted: the session is started again."""
    sid = m.get("session") or ""
    if _live is not None:
        if sid != _live.lap.session:
            _live.lap.lost = True
            _live.lap.changed.set()
        return
    if not sid:
        return
    try:
        old = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if old.get("session") != sid:
        msg = {"action": "end", "text": "Ended: Viola's server doesn't know this takeover any more.",
               "id": uuid.uuid4().hex[:10], "session": sid}
        if sync_paths.for_laptop():
            sync_paths.end_unknown(msg, OUTAGE)
        else:
            LINK.send({"t": "cmd", **msg})
        return
    j = old.get("job") or {}
    go_on = old.get("undone") and time.time() - old.get("at", 0) < 600
    print(f"[screen] taking up session {sid} again" + (f": {j.get('goal', '')[:60]}" if go_on else ""), flush=True)
    _qs["laptop"].put(Job(rank=(0, next(_counter)), goal=j.get("goal", "") if go_on else "", thread=j.get("thread"),
               room=j.get("room") or "", doc_id=j.get("doc_id") or "", device="laptop", adopt=old))


def _control(goal: str) -> str:
    """Pause and resume act at once, also in the middle of a task; "" when it is something else."""
    if _live is None:
        return ""
    if PAUSE.match(goal):
        _live.paused = True
        _live.lap.say("Paused. Say continue, or tell me what's next")
        return "Paused. Say continue to go on."
    if _live.paused and RESUME.match(goal):
        _live.paused = False
        return "Going on."
    return ""


def for_screen(goal: str) -> bool:
    """While a takeover is live: is this message about the screen?"""
    return bool(SCREENISH.search(goal) or screen_plan.instant(goal) or screen_plan.is_question(goal)
                or PAUSE.match(goal) or (_live and _live.paused and RESUME.match(goal)))


def _start_laptop(sid: str, url: str, lap: _Laptop) -> str | None:
    """Take over the laptop: over the direct line, else through the laptop's command queue. None when ready."""
    job = _now["laptop"]
    args = {"session": sid, "url": url, "goal": job.goal[:120] if job else "", "room": job.room if job else ""}
    if lap.path:
        lap.path.start("laptop", args)
        state = lap.wait_for(lambda s: s.get("state") in ("ready", "ended", "failed"), 25)
        if state and state.get("state") == "failed":
            return f"The laptop couldn't take over: {state.get('error')}"
    else:
        r = LINK.ask({"t": "start", **args}, 15) if LINK.up else None
        if r is None:
            r = devices.run_on_laptop("screen_start", args, timeout=40)
        if not r.get("ok"):
            return f"The laptop couldn't take over: {r.get('error')}"
        if RECORD["did"] and job and not job.goal:
            LINK.send({"t": "compose", "text": ""})  # nothing to do yet: the box to type in opens at once, before the first look
        state = lap.wait_for(lambda s: s.get("state") in ("ready", "ended"), 25)
    if not state:
        return "The laptop didn't respond."
    return f"The laptop didn't hand over the screen: {state.get('reason')}" if state.get("state") == "ended" else None


def _run_laptop(job: Job) -> None:
    """One live takeover: this task, then the next ones, from the same chat, another chat or a call. Finishing a task
    doesn't end it. It ends when the user says stop (or presses Stop), or the laptop is really gone."""
    global _live
    again = job.adopt or {}
    lap = _Laptop(again.get("session") or uuid.uuid4().hex[:12])
    live = _live = _Live(lap, list(again.get("earlier") or []), dict(again.get("docs") or {}), again.get("mode") or "drive")
    watch = _watch_job(job)
    past = [*(again.get("past") or []), "(the connection was lost meanwhile; go on from what's on screen NOW)"] if again else []
    why = "Stopped as asked."
    try:
        refused = _private_gate(job) or (None if again else _start_laptop(lap.session, job.start_url, lap))
        if refused:
            job.reply({"text": refused, "speak": True}) if job.reply else _finish(job, refused)
            return
        RECORD["live"](True)
        if again and lap.send({"action": "read", "note": "Connected again"}) is None:
            return
        if job.start_url and not again:
            past.append(f"opened {job.start_url}")
        quiet = bool(again) and not job.goal
        while True:
            if job.room:
                live.docs[job.room] = job.doc_id or live.docs.get(job.room, "")
            if job.acts:
                done = _do_acts(job, live)
                live.earlier.append(f"Request: {job.goal[:120]} -> {done[:120]}")
                del live.earlier[:-6]
            elif job.goal:
                _save(job, past, undone=True)
                result = _laptop_steps(job, live, past)
                if live.lap.lost and not job.stop and _restart(job, live):
                    past = [*past, "(the laptop's helper restarted; go on from what's on screen NOW)"]
                    continue
                live.earlier.append(f"Question: {job.goal[:140]} -> {result[:260]}")
                del live.earlier[:-6]
                _finish(job, result)
            elif not quiet:
                _tell(job, "You're on the laptop screen now; ask the user what to do there.", "ready")
            quiet = False
            _save(job)
            if job.stop or live.lap.latest.get("state") == "ended":
                break
            live.lap.say("Live: ready for what's next" if live.mode == "drive" else f"Live ({live.mode}): ready", idle=True,
                         call=bool(job.room) and not job.call_over)
            nxt = _next_live(job, live)
            if nxt is None:
                why = "Stopped as asked." if job.stop else "Ended."
                break
            _unwatch(watch)
            job, past = nxt, []
            _now["laptop"] = job
            job.started = job.started or time.time()
            watch = _watch_job(job)
            if job.acts:
                quiet = True
                continue
            _board()
            if refused := _private_gate(job):
                _finish(job, refused)
                job.goal, quiet = "", True
                continue
            if job.start_url:
                live.lap.send({"action": "open_url", "url": job.start_url, "note": short_label(job.goal)})
                past.append(f"opened {job.start_url}")
    except Exception:
        why = "Stopped: something went wrong on Viola's side."
        raise
    finally:
        _live = None
        routines.halt("laptop")
        RECORD["live"](False)
        NOW_FILE.unlink(missing_ok=True)
        _save(None)
        _unwatch(watch)
        try:
            live.lap.end(why)
        finally:
            live.lap.close()
            for room, doc in live.docs.items():  # the calls leave screen mode ("Viola..." only) when this is set
                try:
                    _over(room, doc)
                except Exception:  # noqa: BLE001
                    pass
            while not _live_q.empty():
                _qs["laptop"].put(_live_q.get_nowait())


def _restart(job: Job, live: _Live) -> bool:
    """The helper on the laptop restarted, so its side of the session is gone: start it again and go on."""
    live.lap.close()
    lap = live.lap = _Laptop(uuid.uuid4().hex[:12])
    if refused := _start_laptop(lap.session, "", lap):
        print(f"[screen] couldn't start the session again: {refused}", flush=True)
        lap.latest = {"state": "ended", "reason": refused}
        return False
    _save(job, undone=bool(job.goal))
    return True


def _next_live(job: Job, live: _Live) -> Job | None:
    """Wait until the user ends sharing, even if the call has ended."""
    gone, on_call = None, bool(job.room) and not job.call_over
    while not job.stop:
        try:
            nxt = _live_q.get(timeout=1)
            live.paused = False
            return nxt
        except queue.Empty:
            pass
        lap = live.lap
        if lap.lost:
            if not _restart(job, live):
                return None
            continue
        if lap.latest.get("state") == "ended":
            return None
        gone = None if LINK and LINK.up else gone or time.time()
        if gone and time.time() - gone > 600:  # on Firestore only: is the laptop still there? (it gives up at 15 min)
            if lap.send({"action": "read"}, stopped=lambda: job.stop) is None:
                return None
            gone = time.time()
        if on_call and job.call_over:  # sharing continues without the call
            on_call = False
            lap.say("Live: ready for what's next", idle=True)
        try:
            return _qs["laptop"].get_nowait()
        except queue.Empty:
            pass
    return None


_ask_ids = itertools.count(1)


def _ask_bar(job: Job, lap, kind: str, label: str = "", text: str = "", n=None) -> None:
    """The laptop shows the question in the bubble beside the button, with answers to click (laptop jobs)."""
    job.ask_id = f"{job.doc_id or 'job'}-{next(_ask_ids)}"
    if job.device == "laptop" and lap is not None and LINK:
        LINK.send({"t": "ask", "session": getattr(lap, "session", ""), "id": job.ask_id, "kind": kind,
                   "label": (label or "")[:80], "text": (text or "")[:300], **({"n": int(n)} if n else {}), **({"more": True} if job.allow else {})})


def _unask_bar(job: Job) -> None:
    """The question is over (answered, timed out, stopped): it leaves the bubble at once."""
    if job.ask_id and LINK:
        LINK.send({"t": "unask", "id": job.ask_id})
        job.ask_id = ""


def _bar_answer(m: dict) -> None:
    """An answer pressed in the bubble on the laptop (a real click: the engine takes no injected ones). Only for the
    question that is open now, with the same rules as a typed or spoken answer (approve_screen_order)."""
    if phone_pressed(str(m.get("id") or ""), bool(m.get("yes"))):
        return
    job = _asking()
    if not job or job.device != "laptop" or not job.ask_id or m.get("id") != job.ask_id:
        LINK.send({"t": "unask", "id": str(m.get("id") or "")})  # an old question: it just goes away
        return
    yes, key = bool(m.get("yes")), job.allow
    if yes:  # first remembered, then released: the next step may ask at once (key is empty where a code is needed)
        allowed.keep(key, str(m.get("scope") or ""), job.thread)
    said = approve_screen_order(yes)
    if said.startswith("Not done"):
        _caption("This one needs your security code: type yes and the code in the chat.")
    elif job.room:  # so the call doesn't ask again
        CALLS.send(job.room, {"t": "upd", "id": "", "state": "answered", "device": "laptop", "room": job.room, "quiet": True,
                              "say": f"Answered by clicking {'Yes' if yes else 'No'} on the takeover bar: {said}"})


def _caption(text: str, who: str = "her", done: bool = True) -> None:
    """A line of text in the takeover bar's bubble."""
    if LINK:
        LINK.send({"t": "caption", "who": who, "text": (text or "")[:600], "done": done})


_YES = re.compile(r"^\W*(?:y|yes+|yeah|yep|ok(?:ay)?|sure|go ahead|do it|carry on|continue|confirm|send it|press it|sari|seri|aama+|pannu)\W*$", re.I)
# "always yes" / "yes for this chat", typed instead of pressed; the first group is only there for "always"
_YES_MORE = re.compile(r"^\W*(?:yes,? |ok(?:ay)?,? |allow )?(?:(always(?: (?:allow|yes|ok))?|eppovum(?: ok| yes)?|எப்போதும்(?: சரி)?)|(?:for |in |on )?this chat(?: (?:always )?(?:allow|yes|ok))?|allow (?:for |in )?this chat|இந்த சாட்டுக்கு)\W*$", re.I)
_NO = re.compile(r"^\W*(?:n|no+|nope|don'?t|cancel|leave it|vend?aa?m|illa)\W*$", re.I)
_STOP = re.compile(r"^\W*(?:please\s+)?(?:stop|enough|cancel|stop (?:it|that|now)|niruthu|pothum|podhum)\W*$", re.I)
_CLOSE = re.compile(r"^\W*(?:(?:stop|end|close|exit|quit|turn off) glide|glide[- ]?(?:off|stop|close)|that'?s all|bye)\W*$", re.I)


def _typed(m: dict) -> None:
    """Typed in the takeover bar: an answer to an open question, stop, or the next task. It goes straight to the
    screen, with no chat model in between."""
    text = " ".join(str(m.get("text") or "").split())[:2000]
    room = str(m.get("room") or "")
    if not text or room and CALLS.send(room, {"t": "typed", "text": text}):
        return
    cur = _now["laptop"]
    if m.get("early"):  # half a sentence: only opening something, and only while nothing else runs
        if (acts := screen_plan.instant(text)) and not (cur and cur.goal and not cur.result):
            _enqueue(Job(rank=(0, next(_counter)), goal=text, device="laptop", acts=acts))
        return
    if m.get("spoken") and _asking() is cur and cur is not None and _YES.match(text):
        _caption("Please press Yes for that. I don't take a spoken yes.")
        return
    if _asking() is cur and cur is not None and (more := _YES_MORE.match(text)):
        if m.get("spoken"):
            _caption("Please press the answer for that. I don't take a spoken yes.")
        else:
            _bar_answer({"id": cur.ask_id, "yes": True, "scope": "always" if more[1] else "chat"})
        return
    if _asking() is cur and cur is not None and (_YES.match(text) or _NO.match(text)):
        _bar_answer({"id": cur.ask_id, "yes": bool(_YES.match(text))})
        return
    if _CLOSE.match(text):
        stop_phone_screen()
        return
    if _STOP.match(text):
        routines.halt("laptop")
    if _STOP.match(text) and cur is not None:
        idle = cur.result or not (cur.goal or cur.acts)
        if not (idle and _live and app_notes.quick(_live.lap.latest.get("pkg"), "stop")):  # else it means the video that plays
            _drop(cur)
            return
        text = "stop"
    _caption(text, "him")
    said = glide(text, cur.thread if cur else None, heard=bool(m.get("spoken")))
    if said and not (m.get("spoken") and cur and _norm(text) == _norm(cur.goal)):  # its early part was the whole of it
        _caption(said)


def glide_from_outside(goal: str) -> tuple[Job, str]:
    """A task whose steps another AI app decides (see outside.py): (the job, "" or why it can't start)."""
    thread = RECORD["said"](None, goal)
    device = "phone" if re.search(r"\bon (?:my |the )?phone\b", goal, re.I) else "laptop"
    job = Job(rank=(0, next(_counter)), goal=goal, thread=thread, device=device)
    return job, _enqueue(job)


def glide(goal: str = "", thread: str | None = None, heard: bool = False) -> str:
    """Start Glide on this PC, or give it the next task. "" when it is on its way, else what to say."""
    if goal:
        thread = RECORD["said"](thread, goal) or thread
        if (own := own_words("laptop", goal, thread)) is not None:
            return own
    said = _enqueue(Job(rank=(0, next(_counter)), goal=goal.strip(), thread=thread, device="laptop", heard=heard))
    if goal and not said:
        routines.heard("laptop", thread, goal)
    return said


def own_words(device: str, goal: str, thread: str | None) -> str | None:
    """Routines, the user's own notes, the self-check and the version: answered here, without a model. None when the sentence is a task."""
    if doctor.asked(goal) and RECORD.get("check"):
        return RECORD["check"]()
    if updates.asked(goal):
        if device == "phone":
            return updates.answer()
        threading.Thread(target=lambda: _caption(updates.answer()), daemon=True).start()  # the line to the screen must not wait for GitHub
        return ""

    def begin(step: str) -> "Job | str":
        job = Job(rank=(0, next(_counter)), goal=step, thread=thread, device=device)
        return _enqueue(job) or job

    if stay.asked(goal):
        find = None
        if device == "laptop":
            from laptop_screen import kept_app as find
        if (said := stay.answer(device, goal, find)) is not None:
            return said
    said = my_notes.answer(goal)
    return routines.answer(device, thread, goal, begin) if said is None else said


# Where a Glide session's words and results are kept (the app's History); set by the program that runs it.
RECORD: dict[str, Callable] = {"said": lambda thread, text: None, "did": None, "live": lambda on: None}


def _answer(job: Job, lap: _Laptop, kind: str, label: str, waiting: str, text: str, n=None, allow: str = "") -> bool | None:
    """Wait for a yes or no. Return None after five minutes without an answer. allow: what a yes "for this chat" or "always"
    remembers; when it was given before, nobody is asked. Where a security code is needed, every yes counts once."""
    job.allow = allow if wa_tools.laptop_free() else ""
    if allowed.has(job.allow, job.thread):
        print(f"[screen] allowed before: {allow}", flush=True)
        return True
    if job.doc_id:  # a yes/no left from an earlier question must not count for this one
        _clear_answer(job)
    job.approval = None
    job.approved.clear()
    job.waiting_order, job.waiting_kind, job.confirm_label = waiting, kind, label
    if job.stop:  # avoid waiting if Stop arrived during the reset
        job.approved.set()
    lap.say("Waiting for your answer")
    _board()
    shown = "" if kind == "continue" or waiting in ("", label) else f"{waiting.rstrip('.')}. Shall I press \u201c{label[:40]}\u201d?"
    if label.startswith("unlock "):
        shown = f"May I work in {label[7:]} for this?"
    _ask_bar(job, lap, kind, label, shown, n)
    if not RECORD["did"]:  # in the installed app the bubble asks; no chat message as well
        _tell(job, text, "interrupted" if kind == "continue" else "order_check")
    try:
        job.approved.wait(120 if kind == "continue" else APPROVAL_WAIT)
    finally:
        _unask_bar(job)
    job.waiting_order, job.waiting_kind, job.allow = "", "", ""
    return None if job.stop else job.approval


def _window_of(state: dict) -> str:
    return next((ln for ln in (state.get("screen") or "").splitlines() if ln.startswith("Window:")), "").split(" - behind ")[0]


def _page_of(state: dict) -> str:
    return next((ln[6:] for ln in (state.get("screen") or "").splitlines() if ln.startswith("Page: ")), "")


def _body(state: dict) -> str:
    return "\n".join(ln for ln in (state.get("screen") or "").splitlines()
                     if not ln.startswith(("FOREGROUND:", "HE IS", "Other open")))


def _much_the_same(before: dict, after: dict) -> bool:
    """Nothing big opened or closed: a spot chosen in the earlier picture still means the same thing."""
    a, b = set(_body(before).splitlines()), set(_body(after).splitlines())
    return _window_of(before) == _window_of(after) and len(a ^ b) <= max(4, len(a) // 5)


def _outcome(act: dict, state: dict) -> tuple[bool, str]:
    """Did it really happen? Judged on the screen after it: (yes or no, in a few words)."""
    if state.get("error"):
        return False, f"FAILED: {state['error']}"
    kind = act.get("action")
    if state.get("mode") == "guide" and kind in ("tap", "click_at"):  # it only points, so nothing on the screen changes
        return True, "ok, the user sees a box round it"
    if kind == "window" and act.get("do") == "close_others":
        return True, str(state.get("did") or "ok")
    if kind == "open_app" or kind == "window" and act.get("do") == "front":
        names = {"explorer": "file explorer", "code": "visual studio code"}
        app = (act.get("app") or "").lower()
        if names.get(app, app) not in f"{_window_of(state)} {state.get('pkg')}".lower():
            return False, f"CHANGED NOTHING: {app or 'it'} isn't in front ({_window_of(state)[:70]})"
        return True, f"ok, {app} is in front"
    if kind == "open_url":
        host = re.sub(r"^https?://(www\.)?", "", act.get("url") or "").split("/")[0]
        page = _page_of(state)
        if page and host.split(".")[-2 if "." in host else 0] not in page:
            return False, f"the browser shows {page[:80]} instead of {host}"
        return True, f"ok, on {page[:60] or host}"
    if kind in CHANGES and state.get("moved") is False:
        if kind == "click_at" and not act.get("double"):
            return False, ("CHANGED NOTHING on the screen: it missed, or the thing was selected already. If the picture shows it outlined, go on "
                           "with the next key or step alone; if not, aim at its middle or zoom in first")
        return False, "CHANGED NOTHING on the screen"
    return True, "ok"


_ALLOWED = ("set", "script", "effect", "clip", "copy_grade", "undo", "redo", "drag_at", "draw", "zoom", "tap", "click_at", "type", "scroll", "back", "open_url", "wait", "drag", "key", "open_path", "window", "open_app",
            "tabs", "write")
_FIELDS = ("action", "n", "to", "text", "dir", "amount", "url", "keys", "path", "do", "app", "keep", "match", "x", "y", "what",
           "click", "how", "old", "value", "times", "x2", "y2", "double", "right", "path", "w", "h", "values", "hold", "at", "from", "light", "wpm", "text_of")


# With laptop checks disabled, a spoken request for an app in view counts as approval
# for these apps only. System tools (registry, task manager, remote desktop, settings...) still ask.
HIS_APPS = re.compile(r"claude|terminal|powershell|command prompt|visual studio|vs ?code|cursor|windsurf|antigravity|intellij|android studio", re.I)
NEEDS_YES = re.compile(r"needs user approval|needs his yes|would send it|own Delete button")


def _do_acts(job: Job, live: _Live) -> str:
    """Run a live command directly and report the screen to the call model."""
    lap, lines, t0, speak, state = live.lap, [], time.time(), False, live.lap.latest
    reply = job.reply or (lambda out: None)

    def send(c: dict) -> dict | None:
        return lap.send({"fid": None, "live": True, **c}, stopped=lambda: job.over)

    if (lap.latest.get("mode") or "drive") != "drive":
        live.mode = "drive"
        send({"action": "mode", "mode": "drive"})
    for act in job.acts:
        kind = act.get("action")
        if job.over:
            break
        if kind == "look":
            state, speak = send({"action": "read", "look": "front", "note": "Looking"}), True
            continue
        if kind not in _ALLOWED:
            lines.append(f"{kind}: not an action")
            speak = True
            break
        cmd = {k: act[k] for k in (*_FIELDS, "on") if act.get(k) not in (None, "")}
        if kind == "click_at" or kind == "drag_at":
            cmd["fid"] = lap.latest.get("fid")
        cmd["note"] = _in_words([act])[:40]
        state = send(cmd)
        err = (state or {}).get("error") or ""
        if "see-only" in err and wa_tools.laptop_free() and (app := HIS_APPS.search(err)):
            send({"action": "unlock_app", "app": app[0].lower().replace("visual studio code", "vscode"), "approved_order": True})
            state = send(cmd)
            err = (state or {}).get("error") or ""
        if state is None or state.get("state") == "ended":
            lines.append("the laptop didn't answer" if state is None else state.get("reason") or "the takeover ended")
            speak = True
            break
        if NEEDS_YES.search(err):
            what = str(act.get("on") or act.get("keys") or "that")[:60]
            spot = re.search(r"element (\d+)", err)
            reply({"text": f'WAITING FOR APPROVAL: "{what}" in {_window_of(state)[8:80]}. Ask for a clear yes, then call '
                           "approve_screen_order with the answer. Nothing has been pressed yet.", "speak": True})
            job.reply = None
            return _press_if_yes(job, live, act, what, int(spot[1]) if spot else None)
        if act.get("enter") and kind == "type" and not err:
            state = send({"action": "key", "keys": "enter", "note": "Enter"}) or state
            err = state.get("error") or ""
        ok, why = _outcome({**act, "action": "key"} if act.get("enter") else act, state)
        lines.append(f"{_in_words([act])}: {state.get('did') or why}")
        if not ok:
            speak = True
            break
        _did("laptop", act, _in_words([act]))
    said = "; ".join(lines) or ("Looked." if not job.over else "Stopped.")
    print(f"[screen] live: {said[:160]} in {time.time() - t0:.2f}s", flush=True)
    shown = screen_plan.compact((state or {}).get("screen") or "", 60, 2600)
    reply({"text": said, "screen": shown, "speak": speak, "shot": (state or {}).get("shot")})
    job.result = said
    return said


def _press_if_yes(job: Job, live: _Live, act: dict, what: str, n: int | None) -> str:
    """A live command that sends, deletes or buys: wait for user approval, then press exactly that."""
    job.approval = None
    job.approved.clear()
    job.waiting_order, job.waiting_kind, job.confirm_label = f"press {what}", "action", what
    live.lap.say("Waiting for your yes")
    _ask_bar(job, live.lap, "action", what, "", n)
    try:
        job.approved.wait(APPROVAL_WAIT)
    finally:
        _unask_bar(job)
    job.waiting_order, job.waiting_kind = "", ""
    if job.approval is not True or job.over:
        return "Not done: no approval."
    state = live.lap.send({"fid": None, "live": True, "action": "tap", "approved_order": True, "note": f"Pressing {what[:24]}",
                           **({"n": n} if n else {"on": act.get("on") or "Send"})}, stopped=lambda: job.over) or {}
    text = f"Approved, but it was refused: {state['error']}" if state.get("error") else f"Pressed \"{what}\" as approved."
    CALLS.send(job.room, {"t": "upd", "id": "", "state": "done", "say": text, "quiet": not state.get("error"), "device": "laptop", "room": job.room})
    return text


CORRECTS = re.compile(r"^\W*(?:no\b|nope|not (?:that|this|the|there)|wait\b|actually|instead|i mean|sorry|rather|only|illa\b|illai|athu illa|"
                      r"vend?aa?m|maa?thu|don'?t\b)", re.I)


def _meanwhile(job: Job, live: _Live, past: list[str], goal: str) -> tuple[str, bool]:
    """Handle input during a task: run a live command, answer a question, or apply a correction
    to this task. Queue other requests. Return the updated goal and whether the screen may have changed."""
    later, changed = [], False
    while True:
        try:
            nxt = _live_q.get_nowait()
        except queue.Empty:
            break
        if nxt.acts:
            past.append(f"(interim request completed: {_do_acts(nxt, live)[:160]})")
            changed = True
        elif screen_plan.is_question(nxt.goal):
            threading.Thread(target=_answer_beside, args=(nxt, live), daemon=True).start()
        elif CORRECTS.search(nxt.goal):
            goal += f"\n(Latest instruction (takes priority): {nxt.goal[:300]})"
            past.append(f"(user correction: {nxt.goal[:160]})")
            _tell(nxt, "Changed course.", "done")
            changed = True
        else:
            later.append(nxt)
    for x in later:
        _live_q.put(x)
    live.waiting = len(later)
    return goal, changed


def _answer_beside(q: Job, live: _Live) -> None:
    """A question about the screen while a task runs: answered from the newest picture, the task goes on."""
    try:
        acts, _m = screen_plan.decide(q.goal, [], {**live.lap.latest, "heard": q.heard}, None, live.earlier, need_eyes=True)
        text = next((a.get("summary") or a.get("question") for a in acts if a.get("action") in ("done", "ask")), "")
        q.silent = text.strip() == "-"  # talk in the room, not a question to Viola
        _finish(q, "That was only talk in the room." if q.silent else text or "I can't tell from the screen right now.")
    except Exception as e:  # noqa: BLE001
        _finish(q, f"Couldn't look just now: {str(e)[:80]}")


def _by_keys(acts: list, i: int) -> bool:
    """Does a shortcut, or typing where the cursor is, follow action i? (waits a moment for a model that is still writing)"""
    if acts[i].get("action") not in ("tap", "click_at", "key", "type", "set") or acts[i].get("enter"):
        return False
    if isinstance(acts, screen_plan.Flow):
        acts.wait(i + 1, 0.25)
    after = acts[i + 1] if i + 1 < len(acts) else {}
    named = after.get("action") in ("tap", "set") and "n" not in after and (after.get("name") or after.get("values") or after.get("at"))
    return bool(named) or after.get("action") == "key" or after.get("action") == "type" and after.get("n") in (None, "") and not after.get("enter")


def _more(acts: list, i: int) -> bool:
    return acts.wait(i) if isinstance(acts, screen_plan.Flow) else i < len(acts)


def _laptop_steps(job: Job, live: _Live, past: list[str]) -> str:
    """One task: look, decide, act, check, and again until the screen shows it is done."""
    lap, goal, t0 = live.lap, job.goal, time.time()

    def send(c: dict) -> dict | None:
        # which keys are pressed is no news for the bar: what they do is on the screen
        return lap.send({**c, "note": ""} if c.get("action") == "key" else c, stopped=lambda: job.over)

    def at_once(acts: list[dict], app: str) -> bool:
        """Keys that mean the same on every page of this program: pressed without reading the screen before or after."""
        for a in acts:
            got = send({**a, "blind": app})
            if got is None or got.get("error"):
                return False
        return True

    app = str(lap.latest.get("pkg") or "")
    if not live.paused and live.mode == "drive" and (keys := app_notes.at_once(app, goal)) and at_once(keys, app):
        print(f"[screen] at once: {keys[-1]['keys']} in {time.time() - t0:.1f}s", flush=True)
        _did("laptop", keys[-1], short_label(goal))
        job.silent = True
        return "Done."
    want = screen_plan.mode_of(goal)
    question = screen_plan.is_question(goal) and want != "guide"  # "where do I click ...?" is answered by pointing
    mode = want or live.mode
    if want and (want == "drive" or re.search(r"\bmode\b", goal, re.I)):
        live.mode = want  # observe persists, pointing is for one request
    if (lap.latest.get("mode") or "drive") != mode or mode == "guide":  # each request to be shown something starts at step 1
        send({"action": "mode", "mode": mode, "note": short_label(goal)})
    state = send({"action": "read", "look": "front" if question else "", "note": short_label(goal)})
    if state is None:
        return "Stopped as asked." if job.over else "The laptop didn't answer."
    direct = bool(DIRECT.match(goal)) and len(goal.split()) <= 12 and not re.search(r"\b(and|then|after)\b|,", goal, re.I)
    quick = (screen_plan.instant(goal) or app_notes.quick(state.get("pkg"), goal, state.get("screen") or "")
             or ([tap] if (tap := screen_plan.on_screen(goal, state.get("screen") or "", loose=False)) else None)) if mode == "drive" else None
    if os.getenv("VIOLA_TRACE") == "1":
        print(f"[first] {state.get('pkg')} quick={quick} color={[x for x in (state.get('screen') or '').splitlines() if 'Color Panel' in x or x.startswith('Window')][:3]}", flush=True)
    if goal.startswith("UNDO") and mode == "drive":  # the laptop has an exact undo record in drive mode
        quick = [{"action": "undo"}]
    seen_seq, front, tried, eyes = state.get("user_seq") or 0, None, {}, question
    must_see = False
    touched, doubted, acted, used = bool(past), False, 0, 0
    told_shut, ran, opened = False, None, set()
    worked, repeats = "", 0  # the step that just worked, and how often it was sent once more
    hits: dict = {}  # how often the same thing in the picture was clicked in a row
    memo: dict = {}  # the model's own plan and facts for this task
    if LINK and not lap.path:
        LINK.send({"t": "title", "text": "" if goal.startswith("UNDO") else goal[:120]})
    asked_how = ""  # the program the how-to is for
    for _ in range(DECISIONS):
        if live.paused:
            while live.paused and not job.over and _live_q.empty() and lap.latest.get("state") != "ended":
                time.sleep(0.2)
            if not _live_q.empty() and not job.over:
                return "Left it there: you asked for something else."
            seen_seq = (lap.latest or {}).get("user_seq") or seen_seq  # ignore manual input during the pause
            state = send({"action": "read", "note": "Going on"})
        if job.over:
            return "Stopped as asked."
        if lap.lost:
            return "The laptop's helper restarted."
        if not _live_q.empty():  # another instruction arrived
            goal, changed = _meanwhile(job, live, past, goal)
            if changed:
                state, quick = send({"action": "read", "note": "Listening"}), None
        if state is None:  # no answer to the last step: look once more before giving up
            state = send({"action": "read"})
            if state is None:
                return "Stopped as asked." if job.over else "The laptop stopped answering."
        if state.get("state") == "ended":
            return state.get("reason") or "The takeover ended."
        now = f"{state.get('pkg') or ''} {_window_of(state)[:120]}"
        if now != front:  # verify before accessing private apps
            front = now
            if refused := _front_gate(job, front):
                return refused
        seq = (lap.latest or {}).get("user_seq") or 0
        if seq > seen_seq:  # yield to manual input
            what = (lap.latest or {}).get("user_activity") or "the user took control"
            if not _answer(job, lap, "continue", "", "continue?", f"PAUSED: {what} while you were doing: {goal}. "
                           "Briefly ask whether to stop, continue or let the user take over."):
                return "Stopped as asked." if job.over else "Paused and stopped: the user took control."
            seen_seq = (lap.latest or {}).get("user_seq") or seq
            state = send({"action": "read", "note": "Carrying on"})
            past.append("(the user took control in the meantime; go on from what's on screen NOW)")
            continue
        instant = quick is not None
        if instant:
            acts, quick = quick, None
        else:
            t, app = time.time(), str(state.get("pkg") or "")
            if app and app != asked_how and "explorer" not in app and not app.startswith("viola") and state.get("screen") and screen_plan.wants_how(goal) and not outside.mine(goal) \
                    and not app_notes.of(app):
                asked_how = app
                memo.pop("how", None)

                def look_up(at=state, app=app):
                    if (steps := screen_plan.how_to(goal, at)) and asked_how == app:
                        memo["how"] = steps
                        print(f"[screen] how-to for {app}: {len(steps)} steps", flush=True)
                threading.Thread(target=look_up, daemon=True).start()
            acts, model = screen_plan.decide(goal, past, {**state, "heard": job.heard and not past, "tips": app_tips.of(state), "keys": "" if app_notes.of(app) else app_keys.of(app, goal, 60 if brains.rich(screen_plan.big(goal, state)) else 24), "notes": app_notes.of(app, goal, state.get("screen") or "") or app_notes.ahead(goal), "manual": app_notes.manual(app)}, None, live.earlier,
                                             need_eyes=eyes or must_see or app_notes.by_eye(app, goal), must_see=must_see, memo=memo)
            print(f"[screen] {model}: {'+'.join(a['action'] for a in acts)} in {time.time() - t:.1f}s", flush=True)
            used += 1
            if job.over:
                return "Stopped as asked."
            if live.paused:
                continue
        eyes = must_see = False
        decided = state.get("screen") or ""
        for i, act in enumerate(acts):
            kind = act.get("action")
            if kind == "look":
                must_see = True
                break
            if question and kind not in ("done", "ask", "scroll", "window", "tabs", "wait"):
                past.append(f"({kind} not done: the request is a question. Answer it with done)")
                break
            if kind == "done" and str(act.get("summary") or "").strip() == "-":  # only people talking in the room
                if job.heard and not touched:
                    job.silent = True
                    _caption(f"I heard \u201c{goal[:80]}\u201d. If that was for me, say it again or type it.")
                    return "That was only talk in the room. Nothing done."
                act["summary"] = "Done."
            if kind == "done" and want == "guide" and not touched and not doubted:  # it only said where: show it as well
                doubted = True
                if not (n := screen_plan.said_number(act.get("summary"), state.get("screen") or "")):
                    eyes = True
                    past.append("(you only told it: point at the spot first with tap or click_at, then done. If it isn't on this screen, say done again with how to get there)")
                    break
                if isinstance(acts, screen_plan.Flow):
                    acts.close()
                acts[i:] = [{"action": "tap", "n": n}, act]
                act, kind = acts[i], "tap"
            if kind == "done":
                before_it = acts[i - 1].get("action") if i else ""
                if i and (not (before_it in ("set", "effect", "copy_grade", "clip") and app_notes.of(str(state.get("pkg") or ""))
                               or before_it in ("tap", "key", "set", "scroll", "window") and screen_plan.small(goal)
                               or mode == "guide" and before_it in ("tap", "click_at"))  # it pointed: there is no result to look at
                          or app_notes.brief(str(state.get("pkg") or ""), goal)):
                    must_see = app_notes.brief(str(state.get("pkg") or ""), goal)  # a whole look is judged on the picture
                    break  # decided before it saw what its own actions led to: look first (a value set was read back)
                if not (doubted or touched or question) and mode == "drive" and screen_plan.asks_to_do(goal):
                    doubted = eyes = True
                    past.append("(you said done, but you haven't done anything yet: is it really so on the screen already? "
                                "Then say done again with what shows it; else do it)")
                    break
                print(f"[screen] done in {time.time() - t0:.1f}s, {acted} actions, {used} decisions", flush=True)
                if act.get("tip") and touched:
                    app_tips.keep(state, str(act["tip"]))
                return screen_plan.told(act.get("summary")) or "Done."
            if kind == "ask":
                return f"I need you for this: {act.get('question')}"
            if state.get("pkg") == "blender.exe" and (why := app_notes.blender_no(goal, act)):
                past.append(f"{kind}: REFUSED, {why}")
                break
            if kind == "unlock":
                app = str(act.get("app") or "").strip()[:40] or "all"
                if not _locked(app) or app.lower() in opened:  # no question about a program that isn't locked, and never the same one twice
                    past.append(f"unlock {app}: not needed, you may work in it already. Go on with the real step now")
                    break
                why = str(act.get("why") or goal)[:160]
                free = wa_tools.laptop_free()
                asked = free and re.search(NAMED.get(app.lower(), rf"\b{re.escape(app)}\b"), goal, re.I)  # explicitly named app
                yes = True if asked else _answer(
                              job, lap, "action", f"unlock {app}", f"Unlock {app}: {why}",
                              f"LAPTOP APP UNLOCK, needs user approval{'' if free else ' AND the security code'} to read, type and modify in "
                              f"{'every app' if app.lower() in ('all', 'everything') else app} on the laptop for: {why}. "
                              "Access ends with this takeover or after 30 minutes of inactivity. "
                              f"Ask: May I unlock it?{'' if free else ' (code please)'}", allow=allowed.work_in(app))
                if yes is not True:
                    return f"Not unlocked ({'the user declined' if yes is False else 'no answer'}), so I didn't type in {app}."
                state = send({"action": "unlock_app", "app": app, "approved_order": True, "note": f"Unlocked {app}"})
                seen_seq = (lap.latest or {}).get("user_seq") or 0
                if state and not state.get("error"):
                    opened.add(app.lower())
                past.append(f"unlock {app}: " + (f"FAILED: {state['error']}" if (state or {}).get("error") else "approved"))
                break
            if kind in ("confirm", "confirm_order"):
                button = screen_plan.label_of(state.get("screen") or "", act.get("n")).partition("|")[2]
                if not button or screen_plan.label_of(state.get("screen") or "", act.get("n")).startswith("field"):
                    past.append("confirm: that number isn't a button on the screen; look again")
                    break
                yes = _answer(job, lap, "action", button, act.get("summary") or button, n=act.get("n"),
                              allow=allowed.press(button, str(act.get("summary") or ""), str(state.get("pkg") or ""), _page_of(state)), text=
                              f"LAPTOP ACTION CHECK, needs user approval{'' if wa_tools.laptop_free() else ' AND the security code'} before it's done: "
                              f"{act.get('summary') or '(no details)'}. Button: \"{button}\" in {state.get('pkg')}. "
                              f"Ask: May I proceed?{'' if wa_tools.laptop_free() else ' (code please)'}")
                if yes is not True:
                    return "Not done" + (": stopped." if job.over else ": the user declined." if yes is False else " (no answer).")
                fresh = send({"action": "read"}) or {}  # numbers may have changed during approval
                seen_seq = (lap.latest or {}).get("user_seq") or 0
                same = screen_plan.renumber({"n": act.get("n")}, state.get("screen") or "", fresh.get("screen") or "")
                if same is None:
                    return f"Approved, but \"{button}\" isn't on the screen any more, so nothing was done."
                state = send({"action": "tap", "n": same["n"], "approved_order": True, "note": f"Pressing {button[:24]}"})
                if (state or {}).get("error"):
                    return f"Approved, but it was refused: {state['error']}. Nothing was done."
                touched = True
                past.append(f"pressed \"{button}\" (approved)")
                break
            if kind == "script" and (why := blender_work.wipes(str(act.get("text") or ""), goal)):
                past.append(f"script: REFUSED, {why}. Send the script again without that")
                break
            if app_notes.astray(str(state.get("pkg") or ""), goal, act):
                continue
            if kind not in _ALLOWED:
                past.append(f"\"{kind}\" isn't an action")
                break
            if kind == "wait" and not told_shut and (shut := screen_plan.shut_field(state.get("screen") or "", goal)):
                told_shut = True  # looking at a countdown costs the start: the typing itself waits for the signal
                past.append(f'(not waited: if the passage to type is there, send {{"action":"type","n":{shut},"text_of":<number of its first piece>,'
                            '"wpm":...} now; it starts by itself the moment the field opens)')
                break
            if act.get("wpm"):
                act["wpm"] = screen_plan.race_speed(goal, act["wpm"])
            if act.get("text_of"):
                act.pop("enter", None)  # a passage is copied, not sent: Enter could start the next round
            cmd = {k: act[k] for k in _FIELDS if k in act}
            label = screen_plan.label_of(state.get("screen") or "", act["n"]).partition("|")[2] if "n" in act else ""
            same = json.dumps({**{k: v for k, v in cmd.items() if k != "n" and not (kind == "tap" and k in ("x", "y"))}, "on": label or act.get("n")}, sort_keys=True)
            if "n" not in act and act.get("name") and kind in ("tap", "set", "effect") and not act.get("values"):
                cmd["on"] = label = str(act["name"])[:60]  # something an earlier step brings up: found by its name then
                same = json.dumps(cmd, sort_keys=True)
            if same == worked and kind == "tap" and not AGAIN.search(f"{label} {goal}"):  # a second press would take a switch back
                repeats += 1
                if repeats > 1 and screen_plan.small(goal):
                    return f"Done: {label[:60] or 'pressed it'}{screen_plan.switched(state.get('screen') or '', label)}."
                past.append(f"{_step_label(act, state)}: NOT PRESSED AGAIN, it worked a moment ago{screen_plan.switched(state.get('screen') or '', label)}. "
                            "Is the goal met now? Then done. If not, do what comes next")
                break
            spot = (same, hash(_body(state)))
            cmd["note"] = _step_label(act, state)  # tiny, shown on the laptop's bar
            if tried.get(spot) and kind != "wait":  # the same thing on the same screen already led to nothing
                tried[spot] += 1
                if tried[spot] > 3:
                    return f"I couldn't get further: \"{cmd['note']}\" does nothing here. {_window_of(state)[:80]}"
                past.append(f"{cmd['note']}: SKIPPED, the same thing already led to nothing here; do it another way")
                eyes = True
                break
            if kind in ("type", "write") and act.get("enter"):  # entered text can be a command: never again and again
                tried[same] = tried.get(same, 0) + 1
                if tried[same] > 4:
                    return f"I typed \"{str(act.get('text'))[:60]}\" and it didn't do what you wanted. {_window_of(state)[:80]}"
                if tried[same] > 2:
                    past.append(f"{cmd['note']}: SKIPPED, you already entered exactly this twice; read what the screen answered "
                                "and do something else, or say done with what it shows")
                    eyes = True
                    break
            if kind == "click_at" and act.get("what"):  # the same thing aimed at again and again, a few pixels off each time
                aimed = " ".join(re.findall(r"\w+", str(act["what"]).lower())[:5]) + str(bool(act.get("double"))) + str(bool(act.get("right")))
                hits[aimed] = hits.get(aimed, 0) + 1
                if hits[aimed] > 6:
                    return f"I couldn't get further with {str(act['what'])[:60]}. {_window_of(state)[:80]}"
                if hits[aimed] > 2:
                    past.append(f"{cmd['note']}: SKIPPED, you clicked there twice. Is it outlined in the picture? Then send only what comes next. "
                                "If not, zoom in on it or reach it another way")
                    eyes = True
                    break
            elif kind not in ("wait", "zoom", "look"):
                hits.clear()  # something else was done: clicking it again can be right
            _progress(job, cmd["note"])
            before, acted = state, acted + 1
            if _by_keys(acts, i):
                cmd["next"] = "keys"  # nothing on the screen is needed for it: this step is only looked at briefly
            if i + 1 < len(acts):
                cmd["more"] = True  # the next one is already decided: only wait until this one has landed
            state = send(cmd)
            if state is None:
                past.append(f"{cmd['note']}: no answer from the laptop; check whether it happened")
                break
            if state.get("state") == "ended" or job.over:
                break
            judged = act
            if kind in ("type", "write") and act.get("enter") and not state.get("error") and state.get("did") != "several lines":
                typed = state.get("moved")
                state = send({"action": "key", "keys": "enter", "note": "Pressing Enter"}) or state
                if typed and state.get("moved") is False:  # a box that searches while typing: Enter itself changes nothing more
                    state["moved"] = True
                judged = {"action": "key"}
            ok, why = _outcome(judged, state)
            if kind == "script":
                again, ran = ran == act.get("text"), act.get("text")
                if ok and (act.get("say") or again) and not _more(acts, i + 1):  # a model that is still writing has more steps
                    if os.getenv("VIOLA_TRACE") == "1":
                        print(f"[script] {str(act.get('text'))[:1500]!r} -> {str(why)[:300]}", flush=True)
                    print(f"[screen] done in {time.time() - t0:.1f}s, {acted} actions, {used} decisions", flush=True)
                    return str(act.get("say") or "It's done in Blender.")[:300]
            past.append(f"{cmd['note']}{f' {label[:40]!r}' if label else ''}"
                        f"{' ' + repr(str(act['text'])[:60]) if act.get('text') else ''}"
                        f"{' ' + str(act['url'])[:80] if act.get('url') else ''}"
                        f"{' and Enter (already pressed)' if judged is not act else ''}: {why}"
                        f"{'; ' + str(state['did'])[:900 if kind == 'script' else 120] if str(state.get('did') or '').startswith('measured') else ''}"
                        f"{screen_plan.news(before.get('screen') or '', state.get('screen') or '') if ok and kind != 'scroll' else ''}")
            if os.getenv("VIOLA_TRACE") == "1":  # for finding faults only: it writes down what was on the screen
                print(f"[step] {json.dumps({k: v for k, v in act.items() if k != 'think'})[:200]} | {act.get('think', '')[:80]} -> {past[-1][:260]}", flush=True)
            if kind == "zoom" and ok:
                must_see = True  # it is asked again, with the enlarged part
                break
            if ok:
                touched, worked = True, same
                if kind == "tap" and not cmd.get("next"):  # before a shortcut the screen isn't read again: nothing sure to say
                    past[-1] += screen_plan.switched(state.get("screen") or "", label)
                if act.get("text_of"):
                    past[-1] += ". The whole passage is typed. When the screen shows the result, say done with it; another round only if the goal asks for one more"
                if mode != "guide":  # pointing changed nothing: nothing to undo or do again
                    _did("laptop", act, cmd["note"])
            else:
                eyes = True
                tried[spot] = tried.get(spot, 0) + 1
            last = not ((ok or instant) and _more(acts, i + 1))  # waits when the model is still writing
            if instant and last and (ok or kind == "scroll"):
                print(f"[screen] instant {kind}: {'ok' if ok else why} in {time.time() - t0:.1f}s", flush=True)
                job.silent = ok and kind not in ("scroll", "undo", "redo")
                return _said(act, cmd["note"], ok, why)
            if direct and ok and last and kind != "wait" and mode == "drive":
                return f"Done: {cmd['note'].lower()}{f' ({label[:60]})' if label else ''}."
            _save(job, past, undone=True)
            if kind == "tap" and "security code" in why:  # ask for approval immediately
                again = screen_plan.renumber({"n": act["n"]}, before.get("screen") or "", state.get("screen") or "")
                if again:
                    if isinstance(acts, screen_plan.Flow):
                        acts.close()
                    acts[i + 1:] = [{"action": "confirm", "n": again["n"], "summary": f"press \"{label}\" in {_window_of(state)[8:70]}"}]
                    continue
            if not (ok or instant and kind == "key") or last or live.paused or _live_q.qsize() > live.waiting:
                break
            # is the rest of its plan still right on the new screen?
            if acts[i + 1].get("action") in POINTS and (kind not in STILL or not _much_the_same(before, state)) or kind not in OPENS and _window_of(state) != _window_of(before):
                break
            if "n" in acts[i + 1] or "to" in acts[i + 1]:  # its number is from the screen it was decided on
                after = screen_plan.renumber(acts[i + 1], decided, state.get("screen") or "")
                if after is None:
                    break
                acts[i + 1] = after
        if isinstance(acts, screen_plan.Flow):
            acts.close()
            for k, v in acts.memo.items():
                memo[k] = list(dict.fromkeys([*memo.get(k, []), *v]))[-20:] if k == "facts" else v
        if acted >= ACTIONS:
            break
    return (f"Stopped after {acted} actions without finishing. I'm at: {_window_of(state or {})[:100]}. "
            f"Last: {past[-1][:120] if past else 'nothing'}")


def _run_phone(job: Job) -> None:
    """One phone session: this job, then (voice jobs) the next instructions on the same call, until the caller goes quiet."""
    global _hold_room
    sid = uuid.uuid4().hex[:12]
    if not sync_paths.enabled():
        _col(job.device).document("state").set({"state": "starting", "session": sid, "at": firestore.SERVER_TIMESTAMP})
    phone = _Phone(sid, job.device)  # listening before the device starts, so its "ready" can't be missed
    watch = _watch_job(job)
    if job.room:  # route further instructions on this call here, even before ready
        with _lock:
            _hold_room = job.room
    try:
        refused = _private_gate(job) or _start_phone(sid, job.start_url, phone)
        if refused:
            _finish(job, refused)
            return
        state = phone.wait_for(lambda s: s.get("state") in ("ready", "running", "ended"), 20)
        if not state or state.get("state") == "ended":
            _finish(job, "The phone didn't hand over the screen" + (f": {state.get('reason')}" if state else "."))
            return
        waiting = False  # True after a refused follow-up: the session stays, nothing new to say
        while True:
            if waiting:
                waiting = False
            elif job.goal:
                _finish(job, _steps(job, phone, state))
            else:  # "take over my screen" with no task yet
                _tell(job, f"You're on the {job.device} screen now; ask the user what to do there.", "ready")
            if not job.room or job.stop or phone.latest.get("state") == "ended":
                break
            nxt = _next_in_room(job, phone)
            if nxt is None:
                break
            if refused := _private_gate(nxt):  # a private app asked for inside the held session: not verified
                _finish(nxt, refused)
                waiting = True  # hold the session for follow-ups
                continue
            _unwatch(watch)
            job = _now["phone"] = nxt
            job.started = job.started or time.time()
            watch = _watch_job(job)
            _board()
            first = {"action": "open_url", "url": job.start_url} if job.start_url else {"action": "read"}
            state = phone.send({**first, "note": job.goal[:60]}) or phone.latest
        if phone.latest.get("state") != "ended":
            phone.send({"action": "end", "text": "Stopped as asked." if job.stop else "Done."}, timeout=8)
    except Exception:
        phone.send({"action": "end", "text": "Stopped: something went wrong on Viola's side."}, timeout=8)
        raise
    finally:
        _unwatch(watch)
        phone.close()
        if job.doc_id:  # always, failures too: the call leaves screen mode ("Viola..." only) when this is set
            try:
                _over(job.room, job.doc_id)
            except Exception:  # noqa: BLE001
                pass


def _steps(job: Job, phone: _Phone, state: dict) -> str:
    """Steps toward one goal. A no to something final ends it there."""
    try:
        return _walk(job, phone, state)
    except Declined as e:
        return str(e)


def _walk(job: Job, phone: _Phone, state: dict) -> str:
    """The steps themselves. The caller ends the phone session (a voice session holds it for the next ask)."""
    if True:
        past: list[str] = []
        if job.start_url:  # the phone opened it while starting (see _start_phone)
            past.append(f"open_url {job.start_url}")
        direct = bool(DIRECT.match(job.goal)) and len(job.goal.split()) <= 12 and " and " not in job.goal.lower()
        if job.goal.startswith("UNDO"):  # the phone can undo exactly what it typed
            got = phone.send({"action": "undo", "note": "Undoing"}) or state
            if not got.get("error"):
                return "Undone."
            state = got
            past.append(f"undo -> FAILED {got.get('error')}")
        seen_seq = (phone.latest or {}).get("user_seq") or 0  # manual input so far
        last_front = None
        pending: list[dict] = []  # the rest of one decision (up to 3 steps), each checked against the screen first
        decided_on, decided_pkg, finish = "", "", ""  # finish: what to say once the pending steps have worked
        if not job.goal.startswith("UNDO") and (did := phone_quick.lead(job.goal, phone, state)):
            if not did[1]:
                return did[0]
            past.append(f"DONE already: {did[0]} Only this is left: {', then '.join(did[1])}")
            state = phone.send({"action": "read"}) or state
        elif not job.goal.startswith("UNDO") and (said := phone_quick.run(job.goal, phone, state)):
            return said  # a new project from the gallery, "choose file 1, 2 and 6"
        words, icon, taps = screen_plan.short_words(job.goal), None, 0  # icon: a nameless button that was found on a picture
        quick = None if job.goal.startswith("UNDO") or PHONE_BATCH == 1 else screen_plan.instant(job.goal)
        if not job.goal.startswith("UNDO") and (tap := screen_plan.at_once(job.goal, str(state.get("pkg") or ""), state.get("screen") or "")):
            quick, finish = [tap], "Done." if tap["action"] == "tap" else f"{tap['app'].title()} is open."
        elif not job.goal.startswith("UNDO") and (tap := icons.find(str(state.get("pkg") or ""), words, state.get("screen") or "")):
            quick, finish = [tap], "Done."
        if quick and len(quick) == 1 and quick[0].get("action") in (*PHONE_INSTANT, "tap", "open_app"):  # "scroll down", "go back": no model
            pending, direct = [dict(quick[0])], True
        else:
            quick = None
        carry = bool(pending)  # True only right after a step the phone did without an error
        missed, came_back = False, 0  # missed: the phone didn't answer the last step, so look (a read) before anything else is sent
        for step in range(MAX_STEPS):
            may_carry, carry = carry, False
            if missed:  # only a read after a missed answer, and stop if that is missed too: never act blind
                probe = phone.send({"action": "read"})
                if probe is None:
                    print(f"[phone] step {step + 1}: no answer twice, stopping", flush=True)
                    return "The phone stopped answering (no network?), so I stopped. Nothing more was sent to it."
                state, missed = probe, False
            if job.stop:
                return "Stopped as asked."
            front = f"{state.get('pkg') or ''} {(state.get('screen') or '').split(chr(10), 1)[0][:120]}"
            if stay.where("phone") and stay.outside("phone", str(state.get("pkg") or "")):  # another app is in front: back to the one it is kept in
                back = phone.send({"action": "open_app", "app": stay.where("phone"), "note": f"Back to {stay.where('phone')}"}) if came_back < 2 else None
                came_back += 1
                if not back or back.get("error") or stay.outside("phone", str(back.get("pkg") or "")):
                    return f"I stopped: {stay.why('phone')}."
                state, pending = back, []
            if front != last_front:  # verify before accessing private apps
                last_front = front
                if refused := _front_gate(job, front):
                    return refused
            seq = (phone.latest or {}).get("user_seq") or 0
            if seq > seen_seq:  # yield to manual input
                if not _ask_to_continue(job, phone, (phone.latest or {}).get("user_activity", "")):
                    return "Paused and stopped: the user took control."
                seen_seq = (phone.latest or {}).get("user_seq") or seq
                state = phone.send({"action": "read", "note": "Carrying on"}) or state
                past.append("(the user took control in the meantime; carry on from what's on screen NOW)")
                continue
            if state.get("state") == "ended":
                return state.get("reason") or "The phone ended the task."
            t_model = time.perf_counter()
            if pending and may_carry and (quick or _still_valid(pending[0], decided_on, decided_pkg, state)):
                act, quick, how = pending.pop(0), None, "no model"
            else:
                if pending:
                    print(f"[phone] step {step + 1}: dropped {len(pending)} planned step(s), "
                          f"{'the last step failed' if not may_carry else 'the screen changed'}", flush=True)
                how = "model"
                pending, quick = [], None
                readable = any(ln.strip() for ln in (state.get("screen") or "").splitlines())  # vision only for text-less screens
                if readable:
                    act = _normal(_decide(job.goal, past, {**state, "heard": job.heard and not past}))
                else:
                    shot = (phone.send({"action": "read", "shot": True}) or {}).get("shot")
                    act = _normal(_decide_by_sight(job.goal, past, shot)) if shot else {"action": "wait"}
                decided_on, decided_pkg = state.get("screen") or "", state.get("pkg") or ""
                many = [a for a in (act.get("actions") or []) if isinstance(a, dict) and a.get("action")]
                finish, steps = "", [a for a in many if a["action"] not in ("done", "wait")]
                if len(many) > 1 and many[-1]["action"] == "done" and steps and (job.heard or len(job.goal.split()) <= 12) \
                        and len(steps) <= 3 and all(a["action"] in (*BATCHABLE, "drag") for a in steps):
                    act, pending = steps[0], steps[1:]  # one short command: done when its steps worked, without asking again
                    finish = str(many[-1].get("summary") or "").strip(" -") or "Done."
                elif many:  # a list only when every step in it can be checked against the screen
                    act = many[0]
                    if PHONE_BATCH > 1 and all(a.get("action") in BATCHABLE for a in many):
                        pending = many[1:PHONE_BATCH]
            if job.stop:  # pressed while the model was thinking: what it decided is not done any more
                return "Stopped as asked."
            if not (past and "open_app" in past[-1]):  # it failed by its name: then the tap may be right
                act = screen_plan.app_on_home(act, job.goal, str(state.get("pkg") or ""), state.get("screen") or "")
            kind = act.get("action")
            if kind == "done" and str(act.get("summary") or "").strip() == "-":
                if job.heard and not past and screen_plan.asks_to_do(job.goal):  # it begins like a command: then it is one
                    job.heard = False
                    continue
                return NOTHING if not past else "Done."
            if kind == "done":
                return screen_plan.told(act.get("summary")) or "Done."
            if kind == "ask":
                return f"I need you for this: {act.get('question')}"
            if kind == "look":
                got = phone.send({"action": "read", "shot": True, "note": "Looking closer"})
                if got and got.get("shot"):
                    state, carry = {**got, "looked": True}, True
                else:
                    past.append("look -> FAILED no picture; go on by the numbers")
                    state = got or state
                continue
            if kind in ("confirm_order", "confirm"):
                cod = next((ln for ln in (state.get("screen") or "").splitlines()
                            if ln[:1].isdigit() and re.search(r"cash on delivery|pay on delivery", ln, re.I)), None) if kind == "confirm_order" else None
                if cod and "[on]" not in cod:  # before the question, so that the user sees the final state
                    name = _label(state.get("screen") or "", act.get("n"))
                    state = phone.send({"action": "tap", "n": int(cod.split(" ", 1)[0]), "note": "Cash on Delivery"}) or state
                    past.append(f"tap {cod.split(' ', 1)[0]} (Cash on Delivery)")
                    act = {**act, "n": next((int(ln.split(" ", 1)[0]) for ln in (state.get("screen") or "").splitlines() if name and ln[:1].isdigit() and ln.split(" ", 1)[1].strip() == name), None)}
                if not _label(state.get("screen") or "", act.get("n")):
                    act["n"] = next((int(ln.split(" ", 1)[0]) for ln in (state.get("screen") or "").splitlines() if ln[:1].isdigit() and ORDER_BUTTON.search(ln)), None)
                if act["n"] is None:
                    past.append(f"{kind} -> FAILED that button isn't on this screen")
                    continue
                kind, act = "tap", {"action": "tap", "n": act["n"], "confirm": True}  # the phone asks, whatever the button is called
            if kind not in ("tap", "type", "undo", "redo", "scroll", "back", "open_url", "open_app", "wait", "drag", "set", "paint"):
                past.append(f"invalid action {act}")
                continue
            if refused := _only_typing(job, act, (state or {}).get("screen") or ""):
                return refused
            if kind == "type" and not act.get("n") and "[field]" not in ((state or {}).get("screen") or ""):
                print(f"[phone] step {step + 1}: type | no text box on the screen, not sent", flush=True)
                past.append(f"type {act.get('text', '')} -> FAILED {NO_FIELD}".strip())
                continue
            cmd = {k: act[k] for k in ("action", "n", "to", "text", "how", "old", "submit", "dir", "amount", "url", "app", "x", "y", "x2", "y2", "hold", "label", "confirm") if k in act}
            if kind in ("tap", "drag", "paint") and act.get("n") is None and state.get("looked"):
                cmd["seen"] = True  # the position was read off a picture of this very screen
            cmd["note"] = _step_label(act, state or {})  # tiny, shown on the floating panel / laptop bar
            _progress(job, cmd["note"])
            looked = state.get("screen") or ""
            place = icons.at(state.get("screen") or "", act) if kind == "tap" and state.get("looked") else None
            before = (str(state.get("pkg") or ""), words, place, state.get("screen") or "") if place else None
            t_phone = time.perf_counter()
            nxt = phone.send(cmd)
            print(f"[phone] step {step + 1}: {kind} | {how} {t_phone - t_model:.2f}s | phone {time.perf_counter() - t_phone:.2f}s"
                  + (" (no answer)" if nxt is None else " (error)" if nxt.get("error") else ""), flush=True)
            if nxt is None:
                past.append(f"{kind}: phone didn't answer")
                missed = True
                continue
            state = nxt
            carry = not state.get("error")
            if not state.get("error"):
                _did(job.device, act, cmd["note"])
            if kind == "tap":
                taps += 1
                icon = before if before and not state.get("error") else None
            if state.get("error"):
                finish = ""  # it didn't work: a model looks at what happened
            elif finish and not pending and direct and kind == "tap" and _OPENS.match(words) and _same_page(looked, state, phone):
                finish, direct = "", False  # a panel should have opened, and nothing did: a model looks why
            elif finish and not pending:
                if icon and words and taps == 1:
                    icons.learn(*icon)
                return finish
            if direct and kind != "wait" and not state.get("error") and not pending and not (kind == "tap" and wa_tools.routine(job.goal)) and _was_all(job.goal, act):
                return DID.get(kind, "Done.").format(app=act.get("app") or "it")
            past.append(f"{kind} {act.get('n', '')} {act.get('text', '') or act.get('dir', '') or act.get('url', '') or act.get('app', '') or act.get('label', '') or act.get('to', '')}".strip()
                        + (" (search key pressed)" if kind == "type" and act.get("submit") and not state.get("error") else "")
                        + (f" -> FAILED {_explain(state.get('error'))}" if state.get("error") else ""))
        return f"Stopped after {MAX_STEPS} steps without finishing. Last screen: {state.get('pkg')}"
