"""What a sentence means, before any model is asked: at once, a question, a mode, a name on the screen. Offline.

    python test_words.py
"""
from __future__ import annotations

import os
import sys
import tempfile

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-words-"), VIOLA_SCREEN_JOBS="0", VIOLA_LISTEN="0")

import viola_local  # noqa: E402,F401  (first: it chooses the local store)
import hear  # noqa: E402
import installed_apps  # noqa: E402
import memory  # noqa: E402
import phone_link  # noqa: E402
import phone_quick  # noqa: E402
import screen_agent  # noqa: E402
import screen_plan as plan  # noqa: E402

fails = 0
installed_apps.find = lambda name: None  # this PC's own programs must not change the answers


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if not ok else ""), flush=True)


def table(title: str, ask, rows: dict) -> None:
    """One check for every row: what is said -> what has to come out."""
    print(f"\n{title}")
    for said, want in rows.items():
        got = ask(said)
        check(f"\u201c{said}\u201d -> {want!r}", got == want, repr(got))


def first(said: str):
    """The first thing an instant command does, in one word or two."""
    acts = plan.instant(said)
    if not acts:
        return None
    a = acts[0]
    return " ".join(str(a[k]) for k in ("action", "dir", "do", "app", "url", "keys", "text") if a.get(k))


SCREEN = """Window: Editor (editor)
1 [button] Play
2 [button] Split
3 [button] Video Clip
4 [button] Delete
5 [tab] Color
6 [button] Save
7 [button] Save
8 [field] Name
9 [button] Export
10 [check, on] Snap
11 [check] Loop
12 [button] Mute audio"""


def main() -> int:
    table("commands that need no model", first, {
        "scroll down": "scroll down", "scroll up": "scroll up", "Please scroll down.": "scroll down", "scroll down a little": "scroll down", "page down": "key pagedown",
        "go back": "back", "back": "back", "forward": "key alt+right", "refresh": "key f5", "reload the page": "key f5", "new tab": "key ctrl+t", "open a new tab": "key ctrl+t",
        "next tab": "key ctrl+tab", "undo": "undo", "undo that": "undo", "redo": "redo", "show desktop": "window show_desktop", "minimize everything": "window show_desktop",
        "press enter": "key enter", "hit escape": "key escape", "type hello": "type hello", "keela scroll pannu": "scroll down", "mela po": "scroll up",
    })
    table("tasks that do need one", first, {
        "open Chrome and find my mails": None, "scroll down until you see the price": None, "type my name in the box": None, "press the blue button": None, "undo the last three cuts": None,
        "go back to the second page and copy the title": None, "refresh my memory about this": None, "": None, "   ": None, "delete everything": None, "send it": None, "new project": None,
    })
    table("close everything except ...", lambda s: plan.keep_open(s).lower(), {
        "close everything except Chrome": "chrome", "Close all apps except Chrome and Claude.": "chrome and claude", "close all other apps except Edits": "edits",
        "close everything": "", "close Chrome": "", "keep Chrome open": "", "everything except Chrome": "",
    })
    table("which mode is asked for", plan.mode_of, {
        "show me where to click": "guide", "guide me through it": "guide", "just watch my screen": "observe", "don't touch anything": "observe", "do it in the background": "background",
        "take control": "drive", "open Chrome": "", "": "",
    })
    table("a question about the screen, or a task", plan.is_question, {
        "what is on my screen": True, "which app is this": True, "is this page open": True, "what did you do before": True, "read this page": True, "can you see this error": True, "can you see this clip? make it brighter": False, "can you see this photo and make it warmer": False,
        "open Chrome": False, "find the price on this page": False, "make the picture brighter": False, "delete this clip": False, "": False,
    })
    table("one small wish, or several parts", plan.small, {
        "split it here": True, "make it warmer": True, "make it warmer and export it": False, "cut every clip": False, "open this, then that": False,
        "find the cheapest flight to Paris on a Tuesday in May for two": False,
    })
    table("politeness is no part of a command", plan.short_words, {
        "please play the video now": "play", "Can you pause it": "pause", "press the play button": "press the play", "delete this": "", "send the message": "",
        "publish it now": "", "a sentence with far too many words to be one button": "",
    })
    table("the button that has this name", lambda s: (plan.on_screen(s, SCREEN) or {}).get("n"), {
        "play": 1, "Play the video": 1, "split": 2, "press split": 2, "open color": 5, "select the clip": 3, "resume": 1, "mute": 12,
        "save": None, "delete": None, "export": None, "press delete": None, "crop": None, "name": None, "": None,
    })
    table("only by its exact name", lambda s: (plan.on_screen(s, SCREEN, loose=False) or {}).get("n"), {"select the clip": None, "split": 2})
    table("an app on the phone by its name", lambda s: (plan.open_named(s) or {}).get("app"), {
        "open Edits": "edits", "launch the camera app": "camera", "open InShot on my phone": "inshot", "Edits open pannu": "edits", "open the first video": None, "open it": None,
        "open a new project": None, "open Edits and play": None, "play": None,
    })
    table("file numbers", phone_quick.numbers, {
        "file number 1 2 and 6": [1, 2, 6], "one two six": [1, 2, 6], "the first and the third one": [1, 3], "choose 3 3 3": [3], "no numbers here": [], "": [],
    })
    table("a sentence with several commands", phone_quick.parts, {
        "Open Edits, create a new project and choose file number 1, 2 and 3": ["Open Edits", "create a new project", "choose file number 1, 2 and 3"],
        "open Edits then play it": ["open Edits", "play it"], "open Edits": ["open Edits"], "choose file 1, 2 and 3": ["choose file 1, 2 and 3"], "": [],
        "make it brighter and warmer": ["make it brighter and warmer"],
    })
    table("phone commands that need no chat model", phone_quick.plain, {
        "open Edits": True, "create a new project": True, "what is the weather": False, "tell me about a new project of mine that I started last week": False,
    })
    table("said to Glide, or talk in the room", hear.meant, {
        "Open Chrome.": True, "please make it darker": True, "can you play it": True, "I like this. Can you put it on every clip?": True, "scroll down": True, "Chrome open pannu": True,
        "I had rice for lunch": False, "that is really nice": False, "yes mum": False, "": False,
    })
    table("another name may follow", hear.names_follow, {"close everything except Chrome": True, "Chrome thavira ellam close pannu": False, "open Chrome": False})
    print("\nwhen a sentence is over")
    for said, quiet, still, own, want in (("Open Chrome.", 0.35, 0.0, False, True), ("Open Chrome", 0.35, 0.5, False, False), ("Open Chrome", 0.8, 0.5, False, True),
                                          ("Open Chrome and", 0.8, 0.8, False, False), ("Open Chrome and", 1.7, 1.7, False, True), ("scroll down", 0.5, 0.0, True, True),
                                          ("make the sky a little", 0.5, 0.0, True, False), ("close everything except Chrome", 0.9, 0.9, False, False)):
        check(f"\u201c{said}\u201d after {quiet} s: {'over' if want else 'go on listening'}", hear.over(said, quiet, still, own) is want)
    table("a breath in the middle", phone_link.unfinished, {
        "Select...": True, "Choose file number": True, "move the": True, "crop it to": False, "Select the clip.": False, "play": False,
    })
    print("\na word that was misheard, and the button it means")
    for said, names, want in (("Drop this photo", "Crop, Rotate, Undo", "Crop this photo"), ("Crop this photo", "Crop, Rotate", "Crop this photo"), ("Delete this", "Crop, Rotate", "Delete this"),
                              ("Rotates it", "Crop, Rotate", "Rotate it"), ("Hello there", "Crop, Rotate", "Hello there"), ("", "Crop", ""), ("Play", "Clay, Crop", "Play")):
        check(f"\u201c{said}\u201d -> \u201c{want}\u201d", phone_link.mended(said, names) == want, phone_link.mended(said, names))

    print("\nthe screen as text")
    check("numbers are counted", plan.numbered(SCREEN) == 12 and plan.numbered("") == 0)
    check("a label by its number", plan.label_of(SCREEN, 2) == "button|Split" and plan.label_of(SCREEN, 99) == "")
    check("words said twice are kept once", "1 [button] Steam" == plan.compact("1 [button] Steam Steam"))
    check("the same thing twice is told once", plan.compact("1 [button] Play\n2 [button] Play") == "1 [button] Play")
    check("two fields of one name both stay", plan.compact("1 [field] Name\n2 [field] Name").count("Name") == 2)
    long = "\n".join(f"{i} [button] Button number {i}" for i in range(1, 400))
    check("a very long page is cut, and says so", plan.numbered(plan.compact(long)) <= 110 and "scroll" in plan.compact(long).splitlines()[-1])
    check("what is new is told", plan.news("1 [button] Play", "1 [button] Pause") == "; appeared: 'Pause'; gone: 'Play'", plan.news("1 [button] Play", "1 [button] Pause"))
    check("nothing new, nothing told", plan.news(SCREEN, SCREEN) == "")
    check("a switch that is on", "on" in plan.switched(SCREEN, "Snap") and "off" in plan.switched(SCREEN, "Loop") and plan.switched(SCREEN, "Play") == "")
    moved = SCREEN.replace("2 [button] Split", "2 [button] Trim\n20 [button] Split")
    check("a number that moved is put right", plan.renumber({"action": "tap", "n": 2}, SCREEN, moved) == {"action": "tap", "n": 20})
    check("what is gone isn't pressed", plan.renumber({"action": "tap", "n": 2}, SCREEN, SCREEN.replace("Split", "Trim")) is None)
    check("of two with one name none is guessed", plan.renumber({"action": "tap", "n": 2}, SCREEN, moved.replace("Trim", "Split").replace("2 [button] Split\n", "", 1) + "\n21 [button] Split") is None)
    check("a place written in the wrong field", plan.spot({"action": "drag", "n": 1, "to": 500, "y2": 300}, SCREEN) == {"action": "drag", "n": 1, "x2": 500, "y2": 300})
    check("a real target stays", plan.spot({"action": "drag", "n": 1, "to": 2, "y2": 300}, SCREEN)["to"] == 2)

    print("\nwhat a model answered")
    n = screen_agent._normal
    check("a step", n({"action": "tap", "n": 1}) == {"action": "tap", "n": 1})
    check("a bare list of steps", n([{"action": "tap", "n": 1}, {"action": "back"}]) == {"actions": [{"action": "tap", "n": 1}, {"action": "back"}]})
    check("a finish written another way", n({"done": "All cut."}).get("action") == "done" and n({"summary": "All cut."}).get("action") == "done", (n({"done": "All cut."}), n({"summary": "x"})))
    for odd in (None, 5, "tap", [], [1], {}, [{"action": "tap"}, 3]):
        check(f"nothing usable in {odd!r}", not n(odd).get("action") and not n(odd).get("actions"))
    check("\u201copen Clock\u201d was all of it", screen_agent._was_all("open Clock please", {"action": "open_app", "app": "Clock"}))
    check("\u201copen the clock timer\u201d isn't done yet", not screen_agent._was_all("open the clock timer", {"action": "open_app", "app": "Clock"}))
    same = {"pkg": "a", "screen": SCREEN}
    check("a second step on the same screen", screen_agent._still_valid({"action": "tap", "n": 2}, SCREEN, "a", same))
    check("not when another app is in front", not screen_agent._still_valid({"action": "tap", "n": 2}, SCREEN, "a", {**same, "pkg": "b"}))
    check("not when the button has changed", not screen_agent._still_valid({"action": "tap", "n": 2}, SCREEN, "a", {**same, "screen": SCREEN.replace("Split", "Delete all")}))
    check("not after an error", not screen_agent._still_valid({"action": "tap", "n": 2}, SCREEN, "a", {**same, "error": "gone"}))

    print("\nwords worth remembering")
    check("no filler, no doubles", memory.keywords("the invoice and the INVOICE for HP") == ["invoice", "hp"], memory.keywords("the invoice and the INVOICE for HP"))
    check("nothing gives nothing", memory.keywords("", None) == [])
    print(f"\n{fails} failed")
    return bool(fails)


if __name__ == "__main__":
    sys.exit(main())
