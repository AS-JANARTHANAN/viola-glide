"""Guide mode: Glide shows where to press, with a box and a few words, and presses nothing itself. No real window is touched.

    python test_guide.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from types import SimpleNamespace

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-guide-"), VIOLA_SCREEN_JOBS="0", VIOLA_LISTEN="0")

import viola_local  # noqa: E402,F401  (first: it chooses the local store)
import laptop_screen as ls  # noqa: E402

fails = 0


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if not ok else ""), flush=True)


class Box:
    left, top, right, bottom = 100, 200, 180, 230

    def xcenter(self) -> int:
        return 140

    def ycenter(self) -> int:
        return 215


def reader(labels: dict[int, str], mode: str = "guide"):
    """A reader over made-up elements; `did` keeps what it showed and pressed."""
    did: list = []
    control = SimpleNamespace(BoundingRectangle=Box())
    r = ls.Reader.__new__(ls.Reader)
    r.__dict__.update(mode=mode, shown=0, labels=labels, kinds=dict.fromkeys(labels, "button"), rects={}, pressed="", final=[], target=0,
                      edits=SimpleNamespace(done=[], remember=lambda *_a: did.append("remember")), did=did)
    r._node = lambda n, shut=False: control
    r.mark = lambda rect, text="": did.append((rect and tuple(rect), text))
    r.point = lambda x, y: did.append((x, y))
    r._click = lambda *a, **k: did.append("click")
    return r


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    r = reader({1: "Export", 2: "", 3: "Delete", 4: "Pay now", 5: "A very long name of a button that goes on and on and on"})
    check("the box goes round the button, the cursor to its middle", r.tap(1, False) is None and r.did == [((100, 200, 180, 230), "Click Export"), (140, 215)], r.did)
    r.tap(2, False)
    check("a button without a name", r.did[2][1] == "Step 2: click here", r.did)
    r.tap(3, False)
    check("a risky one is only shown", r.did[4][1] == "Step 3: click Delete" and "click" not in r.did, r.did)
    r.tap(4, False)
    check("so is one that pays: the user decides", r.did[6][1] == "Step 4: click Pay now" and "click" not in r.did, r.did)
    r.tap(5, False)
    check("long names are cut", len(r.did[8][1]) <= 60, r.did[8])
    check("nothing goes on the undo list", "remember" not in r.did)
    for a in ("type", "key", "open_app", "drag", "scroll", "write", "tabs"):
        check(f"guide mode does not {a}", a not in ls.MODES["guide"])
    d = reader({1: "Delete"}, "drive")
    check("outside guide mode a risky button still asks first", "approval" in (d.tap(1, False) or "") and not d.did, d.did)

    import screen_agent
    import screen_plan as sp

    for text, want in {"the Export button, top right of the toolbar": "Export", "Export": "Export", "the scissors icon": "scissors", "Crop (second from left)": "Crop", "": ""}.items():
        check(f"the name out of {text!r}", ls.short_name(text) == want, ls.short_name(text))
    for text, want in {"Sign in to Google": "Sign in to Google", "~split": "split", "(icon at 72 553)": "", "one two three four five six seven eight nine": "one two three four five six\u2026"}.items():
        check(f"beside the button: {text!r}", ls.fits(text) == want, ls.fits(text))
    for text in ("show me where to click to export", "where do I click to crop this", "where is the export button", "where's the crop tool", "which button do I press", "export panna enga click pannanum",
                 "crop button enga iruku", "export button kaattu", "\u0b8e\u0b99\u0bcd\u0b95 \u0b95\u0bbf\u0bb3\u0bbf\u0b95\u0bcd \u0baa\u0ba3\u0bcd\u0ba3\u0ba3\u0bc1\u0bae\u0bcd", "\u0b8e\u0b95\u0bcd\u0bb8\u0bcd\u0baa\u0bcb\u0bb0\u0bcd\u0b9f\u0bcd \u0baa\u0b9f\u0bcd\u0b9f\u0ba9\u0bcd \u0b8e\u0b99\u0bcd\u0b95\u0bc7 \u0b87\u0bb0\u0bc1\u0b95\u0bcd\u0b95\u0bc1"):
        check(f"shown with a box: {text}", sp.mode_of(text) == "guide", sp.mode_of(text))
    for text in ("where is my file", "click the export button", "open the menu", "how do I export this", "where is Chennai", "close the tab", "go to the settings tab", "what does this button do"):
        check(f"not guide mode: {text}", sp.mode_of(text) != "guide")
    check("internal words are left out of the answer", sp.told("This is a MODE guide - I pointed at the spot. Press the Export button (element 6) at the top right.") == "Press the Export button at the top right.")
    icons = "Window: Practice\n4 [button] (icon at 432 890)\n5 [button] (icon at 500 890)\n6 [text] Hello"
    check("an answer that names a button's number", sp.said_number("Click the T icon (number 5) at the bottom.", icons) == 5)
    for text in ("Click the T icon.", "Click number 9.", "Read number 6.", "Number 4 or number 5.", "You have 5 files."):
        check(f"no button to point at: {text}", sp.said_number(text, icons) == 0)
    check("an ordinary answer stays", sp.told("You have 3 files (2 new).") == "You have 3 files (2 new)." and sp.told("Dark mode is on.") == "Dark mode is on.")
    still = {"moved": False, "mode": "guide", "screen": "", "pkg": "chrome.exe"}
    for act in ({"action": "tap", "n": 1}, {"action": "click_at", "x": 1, "y": 2}):
        check(f"{act['action']}: pointing counts as done though nothing moves", screen_agent._outcome(act, still)[0])
        check(f"{act['action']}: outside guide mode it doesn't", not screen_agent._outcome(act, {**still, "mode": "drive"})[0])
    check("a place that couldn't be shown is still a failure", not screen_agent._outcome({"action": "tap", "n": 1}, {**still, "error": "gone"})[0])
    s = ls.Session.__new__(ls.Session)
    s.indicator = SimpleNamespace(say=lambda _t: None)
    for mode, act, goes in (("guide", "mode", False), ("drive", "mode", False), ("drive", "read", False), ("drive", "wait", False), ("drive", "tap", True), ("guide", "tap", False)):
        r = reader({1: "Next"}, mode)
        r._pick = lambda: 0
        r.tap = lambda *a, **k: None
        try:
            s._do(r, act, {"action": act, "n": 1, "mode": "drive"})
        except AttributeError:
            pass  # the rest of the step needs a real window
        check(f"{act} in {mode} mode {'takes the box away' if goes else 'leaves the box'}", ((None, "") in r.did) == goes, r.did)
    import brains
    for text, want in {"00:00": "", "00:00 open Chrome": "open Chrome", "[00:01] crop it": "crop it", "00:00 - 00:02": "", "...": "", "open Chrome": "open Chrome", "set it to 10:30": "set it to 10:30", "5": "5"}.items():
        check(f"written down: {text!r}", brains.spoken(text) == want, brains.spoken(text))

    screen = "Window: Practice icons - Chrome\n4 [button] (icon at 432 890)\n5 [button] (icon at 500 890)"

    def task(goal: str, *answers) -> tuple:
        """The real task loop with a pretend laptop and a pretend model: (what the user is told, the steps, model rounds)."""
        steps, asked, state = [], [], {"screen": screen, "pkg": "chrome.exe", "moved": False, "user_seq": 0, "state": "ok", "mode": sp.mode_of(goal) or "drive"}

        def send(cmd, **_k):
            steps.append(cmd)
            state["mode"] = cmd.get("mode") or state["mode"]
            return dict(state)

        def decide(_goal, past, *_a, **_k):
            asked.append(list(past))
            return [dict(a) for a in answers[min(len(asked), len(answers)) - 1]], "pretend"
        lap = SimpleNamespace(ending=False, over=False, send=send, latest=dict(state), session="t", path="", lost=False)
        job = screen_agent.Job(1, goal=goal, device="laptop")
        old = sp.decide, screen_agent._front_gate, screen_agent._save, screen_agent._progress, screen_agent._did
        sp.decide, screen_agent._front_gate, screen_agent._save, screen_agent._progress, screen_agent._did = decide, lambda *_a: "", lambda *_a, **_k: None, lambda *_a: None, lambda *_a: None
        try:
            said = screen_agent._laptop_steps(job, screen_agent._Live(lap), [])
        finally:
            sp.decide, screen_agent._front_gate, screen_agent._save, screen_agent._progress, screen_agent._did = old
        check(f"starts at step 1: {goal[:30]}", sp.mode_of(goal) != "guide" or [s["action"] for s in steps][:1] == ["mode"], steps)
        return said, [s for s in steps if s["action"] in ("tap", "click_at")], asked

    only_said = {"action": "done", "summary": "Click the T icon (number 5) at the bottom."}
    said, steps, asked = task("show me where to click to add text", [only_said])
    check("a model that only says where still gets a box, in one round", [s["n"] for s in steps] == [5] and len(asked) == 1 and said == "Click the T icon at the bottom.", (said, steps, len(asked)))
    said, steps, asked = task("where do I click to add text?", [{"action": "tap", "n": 5}, only_said])
    check("a question about where to click is answered by pointing", [s["n"] for s in steps] == [5] and len(asked) == 1, (said, steps, asked))
    said, steps, asked = task("show me where to click to add text", [{"action": "done", "summary": "Open the Edit menu first."}])
    check("nothing to point at: asked once more, then its answer counts", not steps and len(asked) == 2 and said == "Open the Edit menu first.", (said, steps, asked))
    said, steps, asked = task("what is on this page?", [{"action": "tap", "n": 5}, {"action": "done", "summary": "Two icons."}], [{"action": "done", "summary": "Two icons."}])
    check("an ordinary question never presses anything", not steps and said == "Two icons.", (said, steps))

    def toolbar(mode: str = "guide"):
        r = reader({1: "Address", 2: "", 3: "", 4: "", 5: "", 6: ""}, mode)
        r.unnamed = {2, 3, 4, 5, 6}
        r.rects = {1: (231, 64, 1557, 95), **{n: (660 + 130 * i, 924, 740 + 130 * i, 1004) for i, n in enumerate(range(2, 7))}}
        r.ring = SimpleNamespace(get=lambda _f: None, newest=lambda: SimpleNamespace(to_desktop=lambda x, y: (int(x * 1.5), int(y * 1.5))))
        return r
    for sent, place, want in ((5, (640, 642), 4), (4, (640, 642), 4), (2, (840, 640), 6), (3, (655, 660), 4), (5, (670, 642), 4)):
        c = {"action": "tap", "n": sent, "x": place[0], "y": place[1], "what": "the text icon"}
        r = toolbar()
        check(f"number {sent} at {place} means icon {want}", r.by_place(c) is None and c["n"] == want and r.labels[want] == "text", (c, r.labels))
    boxes = [(790, 924, 870, 1004), (920, 924, 1000, 1004)]
    for text, box, want in (("or-a", (800, 940, 990, 990), True), ("T", (940, 940, 980, 990), True), ("Cut", (930, 940, 990, 990), False), ("or-a", (100, 100, 200, 120), False), ("\u0bb5\u0bc6\u0b9f\u0bcd\u0b9f\u0bc1", (930, 940, 990, 990), False)):
        check(f"letters read into an icon: {text} {box[0]}", ls.icon_scraps(text, box, boxes) == want)
    c = {"action": "tap", "n": 5, "x": 200, "y": 200}
    check("a place where no icon is: nothing is pressed", "Refused" in (toolbar().by_place(c) or "") and c["n"] == 5)
    c = {"action": "tap", "n": 1, "x": 640, "y": 642}
    check("a button with a name goes by its number", toolbar().by_place(c) is None and c["n"] == 1)
    r, c = toolbar("drive"), {"action": "tap", "n": 5, "x": 770, "y": 642, "what": "delete icon"}
    r.by_place(c)
    check("a nameless bin called delete needs a yes", "needs user approval" in (r.tap(c["n"], False) or "") and "click" not in r.did, r.did)

    r = reader({6: "Export"})
    r.rects, r.ring = {6: (100, 200, 180, 230)}, SimpleNamespace(get=lambda _f: None, newest=lambda: SimpleNamespace(to_desktop=lambda x, y: (int(x), int(y)), grid=None))
    r._spot_of = lambda *_a: None
    r._see_only = lambda: ""
    r._beside = lambda _w, x, _y: x
    r.change = lambda *_a: (None, None)
    r.front = lambda: None
    old, ls.eye.element_at = ls.eye.element_at, lambda x, y: ("Export", "button", 0)
    said = r.click_at({"x": 120, "y": 210, "what": "the Export button, top right of the toolbar"})
    r.click_at({"x": 400, "y": 500, "what": "the scissors icon, first from the left"})
    ls.eye.element_at = old
    check("a spot on a button gets the button's own box and name", said is None and r.did[0] == ((100, 200, 180, 230), "Click Export"), (said, r.did))
    check("a spot on something drawn gets a small box and the short name", r.did[2:3] == [((378, 478, 422, 522), "Step 2: click scissors")], r.did)
    sent: list = []
    bar = ls._EngineIndicator.__new__(ls._EngineIndicator)
    bar._send = sent.append
    bar.mark((1.4, 2, 3, 4), "x" * 200)
    bar.mark(None)
    check("the bar gets whole numbers and short words", sent[0] == {"type": "guide", "rect": [1, 2, 3, 4], "text": "x" * 80} and sent[1]["rect"] is None, sent)


if __name__ == "__main__":
    main()
    print(f"\n{fails} failed", flush=True)
    sys.exit(1 if fails else 0)
