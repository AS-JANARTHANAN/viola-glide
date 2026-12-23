"""Viola on this PC, in one program: Glide (seeing and using the screen), the chat, and everything kept in History.

It runs with any one key: OpenAI, Anthropic, Gemini, OpenRouter or Groq, paid or free. The window (Viola.exe) starts it and
talks to it over a loopback port with a secret from link.json; a phone on the same Wi-Fi joins over sync when it is paired.
Everything it keeps stays in VIOLA_DATA on this PC. There is no server. Voice is only a way to give a task: the microphone in the bar.

    pythonw viola_local.py
"""
from __future__ import annotations

import http.server
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if not os.getenv("VIOLA_DATA"):
    os.environ["VIOLA_DATA"] = str(Path(os.getenv("LOCALAPPDATA") or Path.home()) / "ViolaApp")
DATA = Path(os.environ["VIOLA_DATA"])
DATA.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("VIOLA_TAG", "ViolaApp")
os.environ["VIOLA_LOCAL"] = "1"
os.environ["VIOLA_STORE"] = "local"
os.environ.setdefault("VIOLA_STORE_PATH", str(DATA / "viola.db"))
os.environ.setdefault("VIOLA_LAPTOP_AUTH", "0")  # it is this PC's own user: a plain yes in the bubble, no code
os.environ.setdefault("VIOLA_ENGINE", str(HERE.parent / "viola.exe"))  # the bar, the cursor and the native eyes
os.environ.setdefault("VIOLA_LOCAL_MEMORY_DIR", str(DATA / "Memory"))

KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "gemini": "GOOGLE_API_KEY",
        "openrouter": "OPENROUTER_API_KEY", "groq": "GROQ_API_KEY"}
NAMES = {"openai": "OpenAI", "anthropic": "Anthropic (Claude)", "gemini": "Google Gemini", "openrouter": "OpenRouter", "groq": "Groq", "ollama": "Ollama", "chatgpt": "ChatGPT plan", "server": "Your own server"}
ENV = DATA / ".env"


def _patient(do):
    """Does something with a file; Windows refuses for a moment while a virus scanner or a second reader has it."""
    for last in (False,) * 20 + (True,):
        try:
            return do()
        except PermissionError:
            if last:
                raise
            time.sleep(0.03)


def settings() -> dict:
    """What the .env holds. A file that can't be read is an error, not an empty one: saving would wipe the keys."""
    out = {}
    try:
        text = _patient(lambda: ENV.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return out
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def save(**changes) -> None:
    """Change settings in the .env (None removes one). Written beside it and swapped in, for this Windows user only."""
    new = settings()
    for k, v in changes.items():
        if v is None:
            new.pop(k, None)
        else:
            new[k] = " ".join(str(v).split())
    new.setdefault("VIOLA_KEYS", "file")  # keys only from here: never a forgotten one from the Windows environment
    tmp = ENV.with_suffix(".new")
    tmp.write_text("".join(f'{k}="{v}"\n' for k, v in new.items()), encoding="utf-8")
    _patient(lambda: os.replace(tmp, ENV))


if not settings().get("VIOLA_PUSH_TOPIC"):
    save(VIOLA_PUSH_TOPIC="space-" + secrets.token_hex(12))
for _k, _v in settings().items():
    if _k.startswith("VIOLA_"):
        os.environ[_k] = _v
os.chdir(HERE)

import allowed  # noqa: E402
import brains  # noqa: E402
import chatgpt_plan  # noqa: E402
import doctor  # noqa: E402
import guard  # noqa: E402
import keycheck  # noqa: E402
import modes  # noqa: E402
import my_notes  # noqa: E402
import routines  # noqa: E402
import outside  # noqa: E402
import own_server  # noqa: E402
import screen_agent  # noqa: E402
import phone_quick  # noqa: E402
import screen_plan  # noqa: E402
import stay  # noqa: E402
import tools  # noqa: E402
import updates  # noqa: E402
from store import firestore  # noqa: E402
from wa_tools import _me  # noqa: E402

NOW = firestore.SERVER_TIMESTAMP


def log(text: str) -> None:
    line = f"[{time.strftime('%d %b %H:%M:%S')}] {guard.clean(text)}"
    try:
        path = DATA / "viola.log"
        if path.exists() and path.stat().st_size > 2_000_000:
            os.replace(path, DATA / "viola.old.log")
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


class _Out:
    """print() of the screen agent goes to the log: there is no console."""

    def write(self, s: str) -> int:
        if s.strip():
            log(guard.clean(s.rstrip())[:400])
        return len(s)

    def flush(self) -> None:
        pass


# --- What the window hears ------------------------------------------------------------------------------------

class Events:
    """A short list of what happened, numbered. The window waits for what comes after the last one it has."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.n = 0
        self.more = threading.Condition()
        self.also = None  # the phone hears the news too, when one is paired

    def add(self, kind: str, **data) -> None:
        with self.more:
            self.n += 1
            self.rows.append({"n": self.n, "kind": kind, **data})
            del self.rows[:-200]
            row = self.rows[-1]
            self.more.notify_all()
        if self.also:
            try:
                self.also(row)
            except Exception as e:  # noqa: BLE001
                log(f"phone news: {type(e).__name__}")

    def after(self, n: int, wait: float = 25.0) -> dict:
        with self.more:
            if n > self.n:  # the window outlived a restart of this program
                n = 0
            self.more.wait_for(lambda: self.n > n, wait)
            return {"n": self.n, "events": [r for r in self.rows if r["n"] > n]}


EVENTS = Events()


# --- History: chats and Glide sessions, in the local store ------------------------------------------------------------

def _title(text: str) -> str:
    words = re.sub(r"\s+", " ", text).strip().split()
    return " ".join(words[:8])[:60].rstrip(" ,.:;") or "Glide"


class History:
    def __init__(self) -> None:
        self.glide = ""  # the thread of the Glide session that is on
        self.lock = threading.Lock()

    def begin(self, title: str, kind: str = "") -> str:
        thread = f"{kind or 'chat'}_{uuid.uuid4().hex}"
        _me().collection("chats").document(thread).set({"title": _title(title), "kind": kind, "created": NOW, "updated": NOW})
        EVENTS.add("threads")
        return thread

    def add(self, thread: str, who: str, text: str, steps: list[str] = (), device: str = "", ok: bool = True) -> str:
        ref = _me().collection("messages").document()
        ref.set({"from": who, "thread": thread, "text": text[:7000], "state": "done", "handled": True, "at": NOW,
                 "source": "glide" if device else "desktop", "device": device,
                 "steps": [{"label": s, "status": "done" if ok else "failed"} for s in steps][-60:]})
        _me().collection("chats").document(thread).set({"updated": NOW, "last": text[:120]}, merge=True)
        EVENTS.add("message", thread=thread, who="viola" if who == "viola" else "you", text=text[:7000],
                   steps=[{"label": s} for s in steps][-60:])
        return ref.id

    def said(self, thread: str | None, text: str) -> str:
        """A task was given to Glide: it belongs to the session that is on, or starts one."""
        with self.lock:
            thread = thread or self.glide or self.begin(text, "glide")
            self.glide = thread
        if not self.pending.pop(thread, None):
            self.add(thread, "sir", text)
        return thread

    pending: dict = {}  # threads whose newest message was already saved by the chat

    def did(self, job, text: str, why: str) -> None:
        if job.thread:
            self.add(job.thread, "viola", text, list(job.trail), job.device, why != "failure")

    def live(self, on: bool) -> None:
        if not on:
            self.glide = ""
        EVENTS.add("glide", on=on)

    def recent(self, thread: str, n: int = 8) -> list[tuple[str, str]]:
        rows = [d.to_dict() or {} for d in _me().collection("messages").where(
            filter=firestore.FieldFilter("thread", "==", thread)).get()]
        rows = sorted((r for r in rows if r.get("at") and r.get("text")), key=lambda r: r["at"])[-n:]
        return [("Viola" if r.get("from") == "viola" else "User", str(r["text"])[:600]) for r in rows]


HISTORY = History()


# --- The chat: one small model call decides between answering and using the screen ---------------------------------------

TALK = """You are Viola, an assistant that lives on the user's own PC and can see and use its screen, and the user's phone when it is
connected. That screen control is called Glide. Reply with JSON only, one of:
{"do":"answer","text":"..."}  a question you can answer from what you know, or small talk. Plain English (or the language the
  user writes in), short: one to four lines. Simple markdown is fine.
{"do":"glide","device":"laptop","goal":"..."}  anything to do, open, find, make, edit, fill in, look up live or check on the
  screen, in any app or site. device: "laptop" (this PC) or "phone", whichever the user means; if they don't say, the one
  the message was typed on. goal: the whole task in clear words,
  with every detail the user gave (names, texts, numbers), using the conversation to fill in "it", "that" or "again".
Prefer glide whenever something should happen or current facts are needed (news, prices, weather, the user's own files).
Never say that you did something: only Glide does things. Never invent facts. You don't speak and place no calls; the user can say a task with the microphone in the Glide bar.
"""


def talk(thread: str, text: str, source: str = "desktop") -> None:
    """Answer a chat message, or hand it to Glide."""
    phone = source == "phone"
    try:
        low = " ".join(text.lower().split()).strip(" .!")
        if phone and re.fullmatch(r"(?:start |open |use )?glide", low):
            answer = "Press Start Glide below and type what to do on this phone."
        elif re.fullmatch(r"(?:start |open |use )?glide(?: pannu| podu| on)?(?: on (?:my |the )?(?:laptop|pc|computer|screen))?", low):
            screen_agent.glide("", thread)
            answer = "Glide is on. Tell me what to do in the bar at the top."
        elif re.fullmatch(r"(?:stop|end|close|turn off) glide|glide (?:off|stop)", low):
            answer = screen_agent.stop_phone_screen()
        elif not phone and (screen_plan.instant(text) or screen_agent.live_laptop(thread) and screen_agent.for_screen(text)):
            answer = _hand_over(thread, text, "laptop")
        elif updates.asked(text):
            answer = updates.answer()
        elif (own := routines.meant(text)) or my_notes.about(text) or doctor.asked(text) or stay.asked(text):
            device = "phone" if phone else "laptop"
            answer = _hand_over(thread, text, device) if own and own[0] == "run" else screen_agent.own_words(device, text, thread)
        elif phone and phone_quick.plain(text):
            answer = _hand_over(thread, text, "phone")  # "open Edits": as he wrote it, at once
        else:
            EVENTS.add("status", thread=thread, text="Thinking")
            told = "\n".join(f"{who}: {said}" for who, said in HISTORY.recent(thread))
            name = settings().get("VIOLA_USER_NAME")
            raw = brains.write(TALK + (f"The user's name is {name}.\n" if name else "") + f"Now: {tools.now_text()}\n",
                               f"{told}\n\nThe newest message, to act on: {text}" + f" (typed on the {'phone' if phone else 'laptop'})", as_json=True)
            got = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
            if got.get("do") == "glide" and str(got.get("goal") or "").strip():
                device = got["device"] if got.get("device") in ("phone", "laptop") else "phone" if phone else "laptop"
                answer = _hand_over(thread, str(got["goal"]), device)
            else:
                answer = str(got.get("text") or "").strip() or "I didn't get an answer from the model. Please try again."
    except Exception as e:  # noqa: BLE001
        log(f"chat failed: {type(e).__name__}: {str(e)[:200]}")
        answer = plain_error(str(e))
    if answer:
        HISTORY.add(thread, "viola", answer)


def needs_keys() -> str:
    """What to say while there is neither a Gemini nor a Groq key; "" when Glide can start."""
    return "Glide needs one free key first, from Gemini or Groq: it listens to you and does your tasks. Add it in Settings, Your AI." if brains.missing() else ""


def _hand_over(thread: str, goal: str, device: str) -> str:
    if needs := needs_keys():
        return needs
    if device == "laptop":
        HISTORY.pending[thread] = True
        return screen_agent.glide(goal, thread)
    return phone_task(thread, goal)


def phone_task(thread: str, goal: str, heard: bool = False) -> str:
    """Give a task to Glide on the phone. "" when it has started, else why not, at once."""
    phone = phone_status()
    if not phone.get("paired"):
        return "No phone is connected yet. Press Connect a phone at the top of the Viola window on your PC."
    if not phone.get("on"):
        return f"{phone['name']} isn't connected right now. Open Viola on it; both have to be on the same Wi-Fi."
    if not phone.get("control"):
        return f"Screen control is off on {phone['name']}. Open Viola there and switch it on, then ask again."
    said = screen_agent.phone_job(goal, thread=thread, heard=heard)
    return "" if said.startswith("Started") else said


def known(thread) -> str:
    """The id of a chat, if it looks like one."""
    return thread if isinstance(thread, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", thread) else ""


def plain_error(text: str) -> str:
    """What went wrong with the model, in words that say what to do. "groq: 429 ..." names the provider."""
    who = re.match(r"(\w+): ", text)
    whose = f"{NAMES[who[1]]}'s" if who and who[1] in NAMES else "This key's"
    text = re.sub(r"https?://\S+", "", text)
    if "no key" in text or not any(brains.tiers().values()):
        return "I have no working key yet. Add one in Settings."
    if "subscription_sharing" in text or "chatgpt" in text and re.search(r"429|limit", text):
        return "Your ChatGPT plan's limit for Viola is reached for now. Manage it at chatgpt.com/settings/usage, or add a free key in Settings as well."
    if re.search(r"401|invalid|unauthor|API key not valid", text, re.I):
        return "The provider doesn't accept this key any more. Check it in Settings."
    if "_spend_limit_exceeded" in text or "_usage_limit_exceeded" in text:
        return next((v for k, v in keycheck.OPENAI_STOPS.items() if k in text), "This key has reached a spend limit at its provider.")
    if re.search(r"insufficient_quota|credit|402|billing", text, re.I):
        return f"{whose} account has no credit left. Add credit there, or another key in Settings."
    if re.search(r"429|rate|limit|quota", text, re.I):
        day = "today" if re.search(r"per ?day|\bRPD\b|\bTPD\b", text, re.I) else "the moment"
        return f"{whose} free limit is used up for {day}. That is not about credit. A second free key in Settings helps."
    if re.search(r"connect|timed? ?out|getaddrinfo|network|resolve", text, re.I):
        return "I can't reach the AI provider. Check the internet connection."
    return "No model answered just now. Please try again in a moment."


# --- Keys ----------------------------------------------------------------------------------------------------------

def check_key(req: dict) -> dict:
    """Is this key good, and is it paid or free? One tiny request. Kept only when it works and save is asked."""
    key = str(req.get("key") or "").strip().strip('"\'')
    provider = str(req.get("provider") or "") or keycheck.provider_of(key)
    if re.match(r"https?://", key, re.I):
        return _server(key, bool(req.get("save")))
    if not key or re.search(r"\s", key) or len(key) < 12:
        return {"ok": False, "state": "invalid", "text": "That doesn't look like an API key."}
    if provider not in KEYS:
        return {"ok": False, "state": "which", "text": "Which provider is this key from?"}
    found = getattr(keycheck, provider)(key)
    name = NAMES[provider]
    text = {"paid": f"{name} key with paid access. Glide gets a picture with every step and uses the strongest models when a step is hard.",
            "free": f"{name} key on the free plan. Glide works fully, within the provider's daily free limit.",
            "invalid": f"{name} doesn't accept this key. Copy it again, in full.",
            "no_credit": f"The key is right, but {name} says its account can't be charged: no credit left, or a spend limit is reached. "
                         "Check Billing and Limits there, then try again.",
            "rate_limited": f"{name} says this key is at its limit right now. Try again in a minute.",
            "unknown": f"I couldn't reach {name} to check the key. Check the internet connection and try again."}[found.state]
    if found.detail in keycheck.OPENAI_STOPS.values():
        text = found.detail
    state = found.state
    if state == "rate_limited" and provider in brains.NEEDED:  # the key is right and only busy: it must not lock him out
        state, text = "paid" if provider == "gemini" else "free", f"{name} key saved. It is at its limit just now and goes on by itself in a while."
    good = state in ("paid", "free")
    if good and req.get("save"):
        save(**{KEYS[provider]: key})
        tiers = {**brains.tiers(), provider: state}
        brains.save_tiers(tiers)
        threading.Thread(target=brains.warm, daemon=True).start()
    return {"ok": good, "state": state, "provider": provider, "name": name, "text": text, "needs": ",".join(brains.missing())}


def _server(pasted: str, keep: bool) -> dict:
    """The address of the user's own AI server was pasted instead of a key."""
    got = own_server.read(pasted)
    found = {"ok": False, "text": got} if isinstance(got, str) else own_server.look(*got, brains.client())
    if not found["ok"]:
        return {"ok": False, "state": "invalid", "provider": "server", "name": NAMES["server"], "text": found["text"]}
    if keep:
        save(**{own_server.URL: found["url"], own_server.KEY: got[1] or None, own_server.MODEL: found["model"], own_server.EYES: "1" if found["eyes"] else "0"})
    text = f"Your server answers with {found['model']}. " + ("It takes pictures of the screen." if found["eyes"] else "It can't see pictures, so Glide gives it the screen's text; apps that are drawn, like editors, need a model that sees.")
    return {"ok": True, "state": "own", "provider": "server", "name": NAMES["server"], "text": text, "needs": ",".join(brains.missing())}


def forget_key(req: dict) -> dict:
    provider = str(req.get("provider") or "")
    if provider == "server":
        save(**{k: None for k in (own_server.URL, own_server.KEY, own_server.MODEL, own_server.EYES)})
        return status({})
    if provider == "chatgpt":
        told = chatgpt_plan.sign_out()
        return {**status({}), "text": "" if told else "Signed out here. To end it at OpenAI too, remove Viola in ChatGPT, Settings, Usage."}
    if provider in KEYS:
        save(**{KEYS[provider]: None})
        brains.save_tiers({k: v for k, v in brains.tiers().items() if k != provider})
    return status({})


def plan(req: dict) -> dict:
    """The ChatGPT plan instead of a key: start signing in, ask how it goes, or stop."""
    do = req.get("do")
    if do == "start":
        return chatgpt_plan.start(done=lambda: threading.Thread(target=brains.warm, daemon=True).start())
    if do == "cancel":
        chatgpt_plan.cancel()
    return chatgpt_plan.state()


def hands(req: dict) -> dict:
    """The Claude app does a task through Glide (viola_mcp.py), or is being connected."""
    do = req.get("do")
    if do == "connect":
        return outside.connect()
    if settings().get("VIOLA_CLAUDE") != "1":  # all the rest comes from the extension, so it is in the Claude app
        save(VIOLA_CLAUDE="1")
        EVENTS.add("claude")
    if do == "hello":
        return {"ok": True}
    if do == "stop":
        return {"text": screen_agent.stop_phone_screen() or "Stopped."}
    if do == "steps":
        return outside.steps(req)
    if not _consent():
        return {"error": "The user hasn't allowed Viola to use the screen yet: Viola, Settings, Your screen."}
    return outside.start(str(req.get("goal") or ""), screen_agent.glide_from_outside)


def status(_req: dict) -> dict:
    tiers = {k: v for k, v in brains.tiers().items() if v in ("paid", "free", "local")}
    plan = modes.choose([keycheck.KeyStatus(k, v) for k, v in tiers.items()])
    mine = settings()
    return {"name": mine.get("VIOLA_USER_NAME", ""), "mode": plan.mode, "needs": ",".join(brains.missing()), "advice": " ".join(plan.advice),
            "keys": [{"provider": k, "name": NAMES[k], "state": "plan" if k == "chatgpt" else "own" if k == "server" else v,
                      "who": chatgpt_plan.account() if k == "chatgpt" else next(iter(own_server.models()), "") if k == "server" else ""} for k, v in tiers.items()],
            "model": (plan.planner or "").partition(":")[2], "smart": (plan.smart or "").partition(":")[2],
            "setup": mine.get("VIOLA_SETUP") == "done", "live": screen_agent.live_laptop(), "consent": _consent(),
            "listen": mine.get("VIOLA_LISTEN") != "0", "hears": _hears(), "speech_model": _speech_model(),
            "allowed": [{"key": k, "name": k[0].upper() + k[1:]} for k in allowed.always()],
            "phone": phone_status(), "claude": mine.get("VIOLA_CLAUDE") == "1",
            "big": mine.get("VIOLA_BIG") or "chatgpt"}


def _speech_model() -> bool:
    import voice_model

    return voice_model.there()


def _hears() -> str:
    """Who writes down what is said: "key", "model" (the speech model on this PC), "pc" (Windows itself: English), or ""."""
    import pc_ears
    import voice_model

    return "key" if brains.ears() else "model" if voice_model.there() else "pc" if pc_ears.program() else ""


def voice(req: dict) -> dict:
    """The speech model for whole sentences on this PC: fetch it, take it away, or how far it is."""
    import voice_model

    do = req.get("todo")
    if do == "get":
        voice_model.fetch()
    elif do == "remove":
        voice_model.remove()
    return voice_model.state()


def _consent() -> bool:
    import laptop_screen

    c = laptop_screen.consent()
    return c["screen"] and c["control"]


def check_up() -> str:
    """What Glide needs and doesn't have, in the user's words."""
    waits = [brains.wait_for(x[0]) for x in brains.chain("fast", False) + brains.chain("smart", False)]
    return doctor.answer({**doctor.facts(DATA, os.getenv("VIOLA_ENGINE", "")), "keys": not brains.missing(), "wait": min(waits, default=0), "consent": _consent(),
                          "listen": settings().get("VIOLA_LISTEN") != "0", "hears": bool(_hears()), "phone": phone_status()})


def consent(req: dict) -> dict:
    yes = bool(req.get("yes"))
    (DATA / "consent.json").write_text(json.dumps({"v": 1, "screen": yes, "control": yes, "mic": yes}), encoding="utf-8")
    if not yes:
        screen_agent.stop_phone_screen()
    return {"ok": True}


def disallow(req: dict) -> dict:
    """Settings: something that was "always" allowed is asked again from now on."""
    allowed.forget(str(req.get("key") or ""))
    return status({})


# --- The phone ------------------------------------------------------------------------------------------------------

def phone_status() -> dict:
    try:
        import phone_link
        return phone_link.status()
    except ImportError:
        return {"on": False}


# --- Requests from the window ------------------------------------------------------------------------------------------

def say(req: dict) -> dict:
    text = " ".join(str(req.get("text") or "").split())[:6000]
    if not text:
        return {"error": "Nothing to send."}
    thread = known(req.get("thread")) or HISTORY.begin(text)
    HISTORY.add(thread, "sir", text)
    threading.Thread(target=talk, args=(thread, text, req.get("source") or "desktop"), daemon=True).start()
    return {"thread": thread}


def start_glide(req: dict) -> dict:
    if not _consent():
        return {"error": "consent"}
    if brains.missing():
        return {"error": "key", "text": needs_keys()}
    said = screen_agent.glide(str(req.get("goal") or ""), str(req.get("thread") or "") or None)
    return {"ok": not said, "text": said}


def threads(_req: dict) -> dict:
    rows = _me().collection("chats").order_by("updated", direction=firestore.Query.DESCENDING).limit(100).get()
    return {"threads": [{"id": d.id, "title": (r := d.to_dict() or {}).get("title") or "Chat", "kind": r.get("kind") or "", "last": r.get("last") or "",
                         "at": r["updated"].timestamp() if hasattr(r.get("updated"), "timestamp") else 0} for d in rows]}


def messages(req: dict) -> dict:
    thread = str(req.get("thread") or "")
    rows = [d.to_dict() or {} for d in _me().collection("messages").where(filter=firestore.FieldFilter("thread", "==", thread)).get()]
    rows = sorted((r for r in rows if r.get("at")), key=lambda r: r["at"])[-200:]
    return {"thread": thread, "messages": [{"who": "viola" if r.get("from") == "viola" else "you", "text": r.get("text") or "", "device": r.get("device") or "",
                                            "steps": r.get("steps") or [], "at": r["at"].timestamp()} for r in rows]}


def remove(req: dict) -> dict:
    """Delete one chat or Glide session from the History, with its messages."""
    thread = str(req.get("thread") or "")
    if thread and thread != HISTORY.glide:
        for d in _me().collection("messages").where(filter=firestore.FieldFilter("thread", "==", thread)).get():
            d.reference.delete()
        _me().collection("chats").document(thread).delete()
        EVENTS.add("threads")
    return {"ok": True}


def profile(req: dict) -> dict:
    if "name" in req:
        save(VIOLA_USER_NAME=str(req["name"])[:40] or None)
    if "listen" in req:
        os.environ["VIOLA_LISTEN"] = "1" if req["listen"] else "0"
        save(VIOLA_LISTEN=os.environ["VIOLA_LISTEN"])
    if req.get("big") in ("chatgpt", "claude"):  # both connected: which of them gets the bigger tasks
        os.environ["VIOLA_BIG"] = req["big"]
        save(VIOLA_BIG=req["big"])
    if req.get("setup"):
        save(VIOLA_SETUP="done")
    return status({})


def phone(req: dict) -> dict:
    import phone_link

    return phone_link.handle(req)


OPS = {"status": status, "say": say, "glide": start_glide, "stop": lambda r: {"text": screen_agent.stop_phone_screen()},
       "threads": threads, "messages": messages, "remove": remove, "check_key": check_key, "forget_key": forget_key, "plan": plan, "hands": hands,
       "profile": profile, "consent": consent, "disallow": disallow, "phone": phone, "voice": voice,
       "events": lambda r: EVENTS.after(int(r.get("after") or 0), min(25.0, float(25 if r.get("wait") is None else r["wait"]))),
       "quit": lambda r: threading.Timer(0.2, stop_all).start() or {"ok": True}}


class Api(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    secret = ""

    def log_message(self, *args) -> None:
        pass

    def do_POST(self) -> None:
        # Only the window: the secret is in a file of this Windows user, and a web page can't send this header.
        if not secrets.compare_digest(self.headers.get("X-Viola", ""), self.secret) or self.headers.get("Origin"):
            self._out(403, {"error": "no"})
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 200_000:
                raise ValueError("size")
            req = json.loads(self.rfile.read(size))
            self._out(200, OPS[req.get("op")](req))
        except Exception as e:  # noqa: BLE001
            log(f"request failed: {type(e).__name__}: {str(e)[:150]}")
            self._out(200, {"error": "That didn't work. Please try again."})

    def _out(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def handle_error(self, request, client_address) -> None:
        pass  # the window closed while it was waiting for news


def stop_all() -> None:
    import laptop_screen

    try:
        (DATA / "link.json").unlink(missing_ok=True)  # first: a new start then knows this one is on its way out
        laptop_screen.stop()
    finally:
        os._exit(0)


def only_one() -> bool:
    """One Viola per Windows user: a second start leaves at once, unless the first is just closing: then it waits for it."""
    import ctypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    end = time.time() + 8
    while True:
        only_one.held = k.CreateMutexW(None, False, f"Local\\{os.environ['VIOLA_TAG']}Brain")
        if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            return True
        k.CloseHandle(ctypes.c_void_p(only_one.held))
        if (DATA / "link.json").exists() or time.time() > end:
            return False
        time.sleep(0.1)


def watch_parent() -> None:
    """Started by the window (VIOLA_PARENT = its process id): when that is gone, this ends too."""
    import ctypes

    pid = int(os.getenv("VIOLA_PARENT") or 0)
    if not pid:
        return
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if h:
        k.WaitForSingleObject(ctypes.c_void_p(h), 0xFFFFFFFF)
        stop_all()


def main() -> None:
    t0 = time.time()
    if not only_one():
        return
    if sys.stdout is None or os.getenv("VIOLA_LOG") == "file":
        sys.stdout = sys.stderr = _Out()
    # Windows' screen readers live as long as one thread of this kind does: this one, to the end. (Made on a thread that
    # ends, they are gone for all the others, and the next use of them crashes the program.)
    sys.coinit_flags = 0  # COINIT_MULTITHREADED
    import comtypes  # noqa: F401
    import laptop_screen

    for kept, value in settings().items():  # the choices made in Settings, not only until the next start
        if kept in ("VIOLA_LISTEN", "VIOLA_BIG"):
            os.environ[kept] = value
    try:
        import phone_link
        phone_link.start()
    except ImportError:
        pass
    except Exception as e:  # noqa: BLE001
        log(f"phone link: {type(e).__name__}: {str(e)[:120]}")
    screen_agent.RECORD.update(said=HISTORY.said, did=HISTORY.did, live=HISTORY.live, check=check_up)
    screen_agent.setup(None, lambda text, thread, why: HISTORY.add(thread or HISTORY.glide or "main", "viola", text))
    laptop_screen.start_link()
    Api.secret = secrets.token_hex(24)
    server = _Server(("127.0.0.1", 0), Api)
    tmp = DATA / "link.new"
    tmp.write_text(json.dumps({"port": server.server_address[1], "secret": Api.secret, "pid": os.getpid()}), encoding="utf-8")
    _patient(lambda: os.replace(tmp, DATA / "link.json"))
    log(f"ready in {time.time() - t0:.2f}s on port {server.server_address[1]}")
    threading.Thread(target=watch_parent, daemon=True).start()
    threading.Thread(target=laptop_screen.prepare, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
