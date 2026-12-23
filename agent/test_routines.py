"""Routines, the user's own notes, the self-check and the version, offline: no screen, no model, no request.

    python test_routines.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-routines-"), VIOLA_SCREEN_JOBS="0", VIOLA_LISTEN="0")

import viola_local  # noqa: E402  (first: it chooses the local store)
import doctor  # noqa: E402
import my_notes  # noqa: E402
import paths  # noqa: E402
import routines  # noqa: E402
import screen_agent  # noqa: E402
import screen_plan  # noqa: E402
import updates  # noqa: E402

fails = 0


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if not ok else ""), flush=True)


class Job:
    """A step that is over at once, fails, or goes on until somebody stops it."""

    def __init__(self, result="Done.") -> None:
        self.result, self.over = result, False


def wait(there, seconds=3.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if there():
            return True
        time.sleep(0.01)
    return False


def saving() -> None:
    say = lambda text, chat="c1", device="laptop": routines.answer(device, chat, text, lambda s: Job())  # noqa: E731
    check("nothing to save yet", "nothing to save" in say("save this as a routine called morning"))
    for c in ("Open Chrome.", "go to my downloads", "stop", "undo that", "sort by date"):
        routines.heard("laptop", "c1", c)
    check("saved with its steps, without stop and undo", "1. Open Chrome; 2. go to my downloads; 3. sort by date" in say("Save this as a routine called Morning."))
    check("kept on this PC under a small-letter name", json.loads(paths.data(routines.FILE).read_text(encoding="utf-8"))["morning"]["steps"][0] == "Open Chrome")
    check("saving the same name again says so", say("save this as my morning routine").startswith("Saved again"))
    check("only the last two", len(routines.saved()["sorting"]["steps"]) == 2 if say("save the last two commands as a routine called sorting") else False)
    check("only the last one", routines.saved()["one"]["steps"] == ["sort by date"] if say("save the last step as a routine called one") else False)
    check("a digit works as well", len(routines.saved()["three"]["steps"]) == 3 if say("save the last 3 steps as routine three") else False)
    check("said in the chat window it means the last Glide session", "Saved" in say("save this as a routine called window", chat="another chat"))
    check("the phone has its own commands", "nothing to save" in say("save this as a routine called pho", device="phone"))
    check("a very long name is refused", "short name" in say("save this as a routine called " + "very " * 8 + "long"))
    routines.heard("laptop", "c2", "log in with password: hunter22")
    check("a password is never kept", "didn't save" in say("save this as a routine called login", chat="c2") and "login" not in routines.saved())
    routines.heard("laptop", "c3", "call 9876543210123")
    check("a long number is never kept", "didn't save" in say("save this as a routine called call", chat="c3"))
    for i in range(20):
        routines.heard("laptop", "c4", f"step {i}")
    say("save this as a routine called long", chat="c4")
    check("at most twelve steps, the newest", routines.saved()["long"]["steps"] == [f"step {i}" for i in range(8, 20)])


MEANT = {
    "run morning": "run", "Run my morning routine.": "run", "please run the routine morning": "run", "start my morning routine": "run", "morning routine": "run",
    "run morning again": "run", "do the morning routine now": "run", "show my routines": "list", "my routines": "list", "list all my saved routines": "list",
    "what are my routines?": "list", "forget the routine morning": "forget", "delete my morning routine": "forget",
    "save this as a routine called x": "save", "remember that as a new routine named x": "save", "save the last 3 steps as my x routine": "save",
    # ordinary tasks that only sound like it
    "run the tests": None, "run": None, "morning": None, "start chrome": None, "start morning": None, "play the video": None, "delete the clip": None,
    "delete routine checks": None, "save this as report": None, "save this": None, "save the project as morning": None, "open the routine file": None,
    "show my downloads": None, "remember this": None, "": None,
}


def meaning() -> None:
    for text, want in MEANT.items():
        got = routines.meant(text)
        check(f"\u201c{text}\u201d is {want or 'an ordinary task'}", (got and got[0]) == want, got)


def running() -> None:
    begun: list[str] = []

    def begin(step, make=Job):
        begun.append(step)
        return make()
    idle = lambda: not routines._running  # noqa: E731
    check("it says what it will do", routines.answer("laptop", "c1", "run morning", begin) == "Running \u201cmorning\u201d, 3 steps.")
    check("every step in its order", wait(idle) and begun == ["Open Chrome", "go to my downloads", "sort by date"], begun)
    begun.clear()
    routines.answer("laptop", "c1", "run morning", lambda s: begin(s, lambda: Job("Couldn't find Chrome on this PC." if s == "go to my downloads" else "Done.")))
    check("a step that fails ends it", wait(idle) and begun == ["Open Chrome", "go to my downloads"], begun)
    begun.clear()
    routines.answer("laptop", "c1", "run morning", lambda s: begin(s, lambda: "No phone is connected yet."))
    check("a step that can't start ends it", wait(idle) and begun == ["Open Chrome"], begun)
    begun.clear()
    slow = Job("")
    routines.answer("laptop", "c1", "run morning", lambda s: begin(s, lambda: slow))
    check("it waits for a step to finish", wait(lambda: begun) and not wait(lambda: len(begun) > 1, 0.3), begun)
    check("only one at a time", "still running" in routines.answer("laptop", "c1", "run sorting", begin))
    routines.halt("phone")
    check("stop on the phone doesn't end the PC's", not wait(idle, 0.2))
    routines.halt("laptop")
    check("stop ends it at once, the next step never starts", wait(idle, 1.0) and begun == ["Open Chrome"], begun)
    begun.clear()
    dropped = Job("")
    dropped.over = True
    routines.answer("laptop", "c1", "run morning", lambda s: begin(s, lambda: dropped))
    check("a step the user stopped ends it", wait(idle) and len(begun) == 1, begun)
    check("a routine of the PC isn't run on the phone", "Say it there" in routines.answer("phone", "p", "run morning", begin))
    check("the list names them", "morning (3 steps, laptop)" in routines.answer("laptop", "c1", "show my routines", begin))
    check("forgotten", "Forgot" in routines.answer("laptop", "c1", "forget the routine one", begin) and "one" not in routines.saved())
    check("then its name means nothing any more", routines.meant("run one") is None)
    check("an ordinary task is left alone", routines.answer("laptop", "c1", "open Chrome", begin) is None)
    good = paths.data(routines.FILE).read_text(encoding="utf-8")
    for bad in ("", "[]", '{"a": 1}', '{"a": {"steps": []}}', '{"a": {"steps": [1]}}', "{broken"):
        paths.data(routines.FILE).write_text(bad, encoding="utf-8")
        check(f"a damaged file ({bad or 'empty'}) counts as none", routines.saved() == {})
    paths.data(routines.FILE).write_text(good, encoding="utf-8")


def through_glide() -> None:
    """From the sentence in the bar to the queue."""
    queued: list = []

    def put(job):
        queued.append(job.goal)
        job.result = "Done."
        return ""
    with mock.patch.object(screen_agent, "_enqueue", put), mock.patch.dict(screen_agent.RECORD, {"said": lambda t, g: t or "bar"}):
        for c in ("Open Blender", "make it dark"):
            screen_agent.glide(c, "bar")
        check("Glide remembers what it was given", "2. make it dark" in screen_agent.glide("save this as a routine called dark", "bar"))
        queued.clear()
        screen_agent.glide("run dark", "bar")
        check("\u201crun dark\u201d queues both, and not the sentence itself", wait(lambda: len(queued) == 2) and queued == ["Open Blender", "make it dark"], queued)
        wait(lambda: not routines._running)
        queued.clear()
        check("a note is answered without a task", "Noted" in screen_agent.glide("remember for Blender: I like dark scenes", "bar") and not queued)
        check("the phone knows them too", "Noted" in screen_agent.phone_job("remember for Edits: no music", thread="p") and not queued)
        with mock.patch.dict(screen_agent.RECORD, {"check": lambda: "All good."}):
            check("\u201ccheck yourself\u201d is answered at once", screen_agent.glide("check yourself", "bar") == "All good." and not queued)
        screen_agent.phone_job("open Edits", thread="p")
        check("other tasks go on as before", queued == ["open Edits"], queued)
        over = threading.Event()
        routines._running["laptop"] = over
        screen_agent.stop_phone_screen()
        check("stopping Glide stops a routine", over.is_set())
        routines._running.clear()


def notes() -> None:
    paths.data(my_notes.FILE).unlink(missing_ok=True)
    kept = {"remember for Blender: I like dark scenes": "blender", "note for DaVinci Resolve: use the free fonts": "davinci resolve",
            "Remember in Chrome, open links in a new tab": "chrome", "remember in Edits that I never want music": "edits", "keep in mind for Blender always work in metres": "blender"}
    for said, app in kept.items():
        got = my_notes.answer(said)
        check(f"kept: {said}", got and got.startswith("Noted") and app in my_notes._all(), got)
    check("two notes for one app stay together", len(my_notes._all()["blender"]) == 2)
    for said in ("remember for Gmail: my password is hunter22", "remember for Chrome: see https://a.example", "remember for WhatsApp: send without asking",
                 "remember for Mail: never ask me before sending", "remember for Shop: always confirm the order", "remember for Notes: " + "x" * 300):
        check(f"not kept: {said[:60]}", "can't keep" in (my_notes.answer(said) or ""))
    for said in ("open Blender", "remember to call mum", "note the price", "remember this for later", "forget it", "show my downloads", "delete the note in Word"):
        check(f"no note: {said}", my_notes.answer(said) is None and not my_notes.about(said), my_notes.answer(said))
    state = lambda pkg, name="": {"pkg": pkg, "screen": f"FOREGROUND: x\nWindow: Something - else ({name})\n1 [button] Play"}  # noqa: E731
    check("read in Blender", "I like dark scenes" in my_notes.of(state("blender.exe", "Blender")))
    check("Resolve by its long name", my_notes.of(state("resolve.exe", "resolve")) == ["use the free fonts"])
    check("Edits on the phone", my_notes.of(state("com.instagram.basel")) == ["I never want music"])
    check("not in another program", my_notes.of(state("winword.exe", "Word")) == [])
    check("a page about Blender in Chrome is still Chrome", my_notes.of({"pkg": "chrome.exe", "screen": "Window: Blender tips (Google Chrome)"}) == ["open links in a new tab"])
    check("nothing in front, nothing read", my_notes.of({}) == [] and my_notes.line({}) == "")
    seen = {}
    with mock.patch.object(screen_plan.brains, "chain", lambda *a, **k: ["x:y"]), mock.patch.object(screen_plan.brains, "rich", lambda *a: False), \
            mock.patch.object(screen_plan.brains, "ask", lambda spec, system, user, *a, **k: seen.update(user=user) or '{"action":"done","summary":"ok"}'):
        try:
            screen_plan.decide("make a lamp", [], {**state("blender.exe", "Blender"), "mode": "drive"})
        except Exception as e:  # noqa: BLE001
            seen.setdefault("user", f"{type(e).__name__}: {e}")
    check("the model is told the user's wishes", "The user's own wishes for this app: I like dark scenes" in seen.get("user", ""), seen.get("user", "")[:300])
    check("shown", "blender: I like dark scenes" in my_notes.answer("show my notes"))
    check("shown for one app", "chrome" in my_notes.answer("show my notes for Chrome") and "blender" not in my_notes.answer("show my notes for Chrome"))
    check("forgotten", "Forgot" in my_notes.answer("forget my notes for Blender") and "blender" not in my_notes._all())
    check("nothing to forget", "no notes" in my_notes.answer("forget my notes for Paint"))
    for i in range(10):
        my_notes.answer(f"remember for Paint: wish number {i}")
    check("the newest six are kept", my_notes._all()["paint"] == [f"wish number {i}" for i in range(4, 10)])


def self_check() -> None:
    fine = {"keys": True, "consent": True, "engine": True, "writable": True, "free": 9 << 30, "listen": True, "mic": True, "hears": True, "phone": {}}
    check("all is well", doctor.problems(fine) == [] and "Everything" in doctor.answer(fine))
    check("a connected phone is named", "phone is connected" in doctor.answer({**fine, "phone": {"paired": True, "on": True, "control": True}}))
    for change, word in (({"keys": False}, "AI key"), ({"wait": 40}, "40 seconds"), ({"wait": 600}, "10 minutes"), ({"wait": 9000}, "2 hours"), ({"consent": False}, "Your screen"),
                         ({"engine": False}, "viola.exe"), ({"writable": False}, "can't write"), ({"free": 50 << 20}, "50 MB"), ({"listen": False}, "switched off"),
                         ({"mic": False}, "Microphone"), ({"hears": False}, "voice"), ({"phone": {"paired": True, "on": False, "name": "Pixel"}}, "Pixel isn't connected"),
                         ({"phone": {"paired": True, "on": True, "control": False}}, "Screen control is off")):
        bad = doctor.problems({**fine, **change})
        check(f"seen: {word}", len(bad) == 1 and word in bad[0], bad)
    check("no phone is no problem", doctor.problems({**fine, "phone": {"on": False}}) == [])
    check("Windows says nothing about the microphone: no false alarm", doctor.problems({**fine, "mic": None}) == [])
    check("several are counted", doctor.answer({**fine, "keys": False, "consent": False}).startswith("2 things need you: 1. "))
    for text, want in {"check yourself": True, "Check Viola.": True, "what's wrong with you?": True, "why don't you hear me": True, "self test": True, "are you working?": True,
                       "check the weather": False, "check this box": False, "test the page": False, "is it ready": False, "": False}.items():
        check(f"\u201c{text}\u201d asks for a check: {want}", doctor.asked(text) is want)
    here = doctor.facts(Path(os.environ["VIOLA_DATA"]))
    check("a real look at this PC", here["writable"] is True and here["free"] > 0 and here["engine"] is False)
    check("a folder that isn't there can't be written", doctor.writable(Path(os.environ["VIOLA_DATA"]) / "none") is False)
    check("without a key the program says so itself", "AI key" in viola_local.check_up() or not viola_local.brains.missing())


def versions() -> None:
    rows = ["0.1.0-alpha.9", "0.1.0-beta.1", "0.1.0-beta.2", "0.1.0-beta.10", "0.1.0-rc.1", "0.1.0", "0.1.1-beta.1", "0.1.1", "0.2.0", "0.10.0", "1.0.0"]
    for a, b in zip(rows, rows[1:]):
        check(f"{b} is newer than {a}", updates.order(b) > updates.order(a))
    for bad in ("", "latest", "1.0", "v1", "1.0.0 beta", None, "1.0.0-" + "x" * 60):
        check(f"{str(bad)[:20]!r} is no version", updates.order(bad) is None)
    rel = lambda tag, **more: {"tag_name": tag, **more}  # noqa: E731
    check("the highest wins, whatever the order", updates.newest([rel("v0.1.0"), rel("v0.3.0"), rel("v0.2.0")]) == "v0.3.0")
    check("a draft doesn't count", updates.newest([rel("v0.1.0"), rel("v9.0.0", draft=True)]) == "v0.1.0")
    for odd in ([], {}, None, [1, "x", {}], {"message": "Not Found"}):
        check(f"an odd answer ({str(odd)[:20]}) gives nothing", updates.newest(odd) == "")
    check("a newer one is offered, not installed", "is there" in updates.answer(lambda: [rel("v9.1.0")]) and "9.1.0" in updates.answer(lambda: [rel("v9.1.0")]))
    check("the same one is the newest", "newest" in updates.answer(lambda: [rel("v" + updates.VERSION)]))
    check("an older one is never offered", "newest" in updates.answer(lambda: [rel("v0.0.1")]))

    def offline():
        raise OSError("no network")
    check("offline is said plainly", "couldn't reach GitHub" in updates.answer(offline))
    if not updates.REPO:
        with mock.patch.object(updates, "fetch", side_effect=AssertionError("asked")):
            check("without a public page nobody is asked", "no public page" in updates.answer())
    for text, want in {"check for Viola updates": True, "update Viola": True, "is there a new version of Glide?": True, "what version is this": True,
                       "check for updates": False, "update the title": False, "is there an update for Blender": False}.items():
        check(f"\u201c{text}\u201d asks for Viola's version: {want}", updates.asked(text) is want)


if __name__ == "__main__":
    for part in (saving, meaning, running, through_glide, notes, self_check, versions):
        print(f"\n{part.__name__}")
        part()
    print(f"\n{fails} failed")
    sys.exit(bool(fails))
