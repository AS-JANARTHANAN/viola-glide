"""Commands that press a button at once, without a model: by its name, and nameless icons that were learned. Offline.

    python test_buttons.py
"""
import os
import tempfile

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-buttons-"), VIOLA_SCREEN_JOBS="0")

import viola_local  # noqa: E402,F401  (first: it chooses the local store)
import brains  # noqa: E402
import icons  # noqa: E402
import screen_agent  # noqa: E402
import screen_plan as sp  # noqa: E402

EDITOR = """1 [button] Close
2 [button] Play
3 [button] Undo
4 [button] Redo
5 [button] Add media
6 [button] Audio
7 [button] Captions
8 [button] Video Clip
9 [text] Audio
10 [button] Delete
11 [button] Export
12 [button] ~split
13 [button] (icon at 72 553)
14 [button] Next"""
fails = 0


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if note and not ok else ""))


class Phone:
    """A pretend phone: answers every step with the screen it is on."""

    def __init__(self, screen: str, error: str = "", pkg: str = "com.example.editor"):
        self.sent, self.latest = [], {}
        self.state = {"state": "running", "pkg": pkg, "screen": screen}
        self.error = error

    def send(self, cmd, timeout=0):
        self.sent.append(cmd)
        return {**self.state, "error": self.error if cmd.get("action") == "tap" and len(self.sent) == 1 else "",
                "shot": "AAAA" if cmd.get("shot") else None}


def run(goal: str, phone: Phone, answers=()) -> tuple[str, int]:
    """(result, how often a model was asked)."""
    asked, left = [], list(answers)

    def model(*_a, **_k):
        asked.append(1)
        return left.pop(0) if left else {"action": "done", "summary": "The model did it"}
    screen_agent._ask_model, old = model, screen_agent._ask_model
    try:
        job = screen_agent.Job(rank=(0, 0), goal=goal, device="phone")
        return screen_agent._steps(job, phone, dict(phone.state)), len(asked)
    finally:
        screen_agent._ask_model = old


def grid(selected=()) -> str:
    """A gallery made here: three across, one photo with a plain stripe in it, as the picture a phone sends."""
    import base64
    import io
    import random

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (720, 1600), "#262626")
    d, pick = ImageDraw.Draw(im), random.Random(4)
    d.rectangle((50, 150, 420, 190), fill="white")
    for i in range(18):
        x, y = i % 3 * 240, 228 + i // 3 * 239
        for _ in range(60):
            a, b = pick.randrange(x, x + 220), pick.randrange(y, y + 220)
            d.rectangle((a, b, min(a + 40, x + 236), min(b + 40, y + 235)), fill=tuple(pick.randrange(256) for _ in range(3)))
        d.ellipse((x + 174, y + 12, x + 226, y + 64), fill="white" if i + 1 in selected else "black", outline="white", width=4)
        d.rectangle((x, y, x + 236, y + 4), fill=tuple(pick.randrange(90, 256) for _ in range(3)))
    d.rectangle((0, 950, 719, 962), fill="#c9a94f")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=60)
    return base64.b64encode(buf.getvalue()).decode()


class Editor:
    """A pretend phone with an editor: start page, the sheet, the gallery, an open project."""

    PAGES = {"home": "1 [button] Ideas\n2 [button] New project\n3 [text] untitled project", "sheet": "1 [button] Carousel\n2 [button] Camera\n3 [button] Gallery",
             "gallery": "1 [button] Close\n2 [button] Recents\n3 [button] New project", "chosen": "1 [button] Close\n2 [button] Recents\n3 [button] Done\n4 [button] New project",
             "project": "1 [button] Close\n2 [button] New project\n3 [button] Play\n4 [button] Undo", "camera": "1 [button] Record", "launcher": "1 [text] Clock"}
    GO = {("home", 2): "sheet", ("sheet", 3): "gallery", ("sheet", 2): "camera", ("chosen", 3): "project", ("project", 1): "home"}

    def __init__(self, page: str):
        self.page, self.sent, self.latest, self.chosen, self.stuck = page, [], {}, set(), False
        self.state = self._now()

    def _now(self) -> dict:
        return {"state": "running", "pkg": "com.android.launcher" if self.page == "launcher" else "com.instagram.basel", "screen": self.PAGES[self.page], "error": ""}

    def send(self, cmd, timeout=0):
        if cmd["action"] != "read":
            self.sent.append(cmd)
        if cmd["action"] == "open_app":
            self.page = "home"
        elif cmd["action"] == "tap":
            if "x" in cmd:
                self.chosen ^= {round((cmd["y"] - 166) / 149.4) * 3 + cmd["x"] // 334 + 1}
                self.page = "chosen" if self.chosen else "gallery"
            elif not (self.stuck and self.page == "chosen"):
                self.page = self.GO.get((self.page, cmd.get("n")), self.page)
        return {**self._now(), "shot": grid(self.chosen) if cmd.get("shot") else None}


def gallery() -> None:
    """New project goes to the gallery; files are chosen by their number, without any model seeing the pictures."""
    import phone_quick as q

    at = q.tiles(grid())
    check("the tiles are found on the picture", len(at) == 18 and abs(at[5][0] - 945) < 15 and abs(at[5][1] - 315) < 12, at)
    for page in ("home", "project", "sheet"):
        for goal in ("Create new project", "நியூ ப்ராஜெக்ட் கிரியேட் பண்ணு"):
            p = Editor(page)
            said, asked = run(goal, p)
            check(f"new project from the {page} opens the gallery ({goal[:6]})", p.page == "gallery" and not asked, (said, asked, p.sent))
    p = Editor("gallery")
    said, asked = run("create new project", p)
    check("the gallery is open already: nothing behind it is pressed", not p.sent and not asked and said == q.OPEN, (said, p.sent))
    def closing(said, pkg="com.sec.android.app.launcher"):
        p = Phone("1 [button] Close\n2 [button] Play", pkg=pkg)
        return q._close_apps(said, p, {"pkg": pkg, "screen": ""}), [(c["action"], c.get("keep")) for c in p.sent if c["action"] == "close_apps"]
    check("close all other apps, as he says it", closing("Close all the other apps without Edits.")[1] == [("close_apps", "Edits")] == closing("close all other apps except Edits")[1])
    check("two may stay", closing("close everything except edits and youtube")[1] == [("close_apps", "edits,youtube")])
    check("all of them", closing("close all apps")[1] == [("close_apps", "")])

    class Shut:
        def __init__(self, error=""):
            self.sent, self.error = [], error

        def send(self, cmd, timeout=12):
            self.sent.append(cmd)
            return {"error": self.error, "pkg": "x", "screen": ""}

    def shut(said, error="", screen="", pkg="com.instagram.basel"):
        p = Shut(error)
        return q._close_one(said, p, {"pkg": pkg, "screen": screen}), [c.get("app") for c in p.sent]
    check("Close, Edits. (with the comma it was heard with)", shut("Close, Edits.") == ("Edits is closed.", ["edits"]), str(shut("Close, Edits.")))
    check("as he may say it", all(shut(x)[1] == ["edits"] for x in ("close the Edits app", "Edits close pannu", "Edits app ah close pannu", "please close edits now", "quit Edits")))
    check("this app", shut("close this app") == ("The app is closed.", [""]) == shut("Close the app."))
    check("not an app: the screen decides", all(shut(x) == (None, []) for x in ("close this project", "close the gallery", "close it", "close the volume panel", "close all apps", "close", "split the clip")))
    check("a name Android doesn't know: the screen decides", shut("close captioning", "NO SUCH APP")[0] is None)
    check("a button with that very name comes first", shut("close edits", screen="1 [button] Close edits") == (None, []))
    check("it isn't open", shut("close chrome", "NOT OPEN")[0] == "Chrome isn't open.")

    import screen_agent as sa
    check("the shorter text for editors keeps the rules", len(sa.EDIT_PROMPT) < len(sa.PROMPT) - 1500 and "Flipkart" not in sa.EDIT_PROMPT and '"action":"done"' in sa.EDIT_PROMPT
          and "Never type passwords" in sa.EDIT_PROMPT and '"action":"set"' in sa.EDIT_PROMPT and '"action":"open_url"' in sa.EDIT_PROMPT and "Always ask before" in sa.EDIT_PROMPT, str(len(sa.EDIT_PROMPT)))
    import brains
    asked, old = [], (brains.chain, brains.rich, brains.ask, brains.wait_for)
    brains.chain = lambda tier, big=True: ["gemini:gemini-3.5-flash-lite", "groq:openai/gpt-oss-120b"] if tier == "fast" else ["gemini:gemini-3.8-flash"]
    brains.rich, brains.wait_for = (lambda *a: False), (lambda spec: 9.0 if spec in resting else 0.0)
    brains.ask = lambda spec, *a, **k: asked.append(spec) or '{"action":"back"}'
    resting = set()
    sa._ask_model("x", None, False)
    resting = {"groq:openai/gpt-oss-120b"}
    sa._ask_model("x", None, False)
    brains.chain, brains.rich, brains.ask, brains.wait_for = old
    check("Groq is asked first, Gemini when Groq's limit is used up", [x.split(":")[0] for x in asked] == ["groq", "gemini"], str(asked))
    import chatgpt_plan as plan
    for event, code in (({"type": "error", "error": {"type": "usage_limit_reached", "message": "The usage limit has been reached"}}, "429"), ({"type": "error", "message": "Bad thing"}, "503")):
        try:
            plan.piece(event)
            check("a failed answer says why", False)
        except plan.PlanError as e:
            check("a failed answer says why", str(e).startswith(code) and "unknown" not in str(e), str(e))
    check("one app or one project is never all of them", all(closing(x) == (None, []) for x in ("close the app", "close this app", "close this project", "close it", "close", "clear the text", "close edits")))
    check("other than which? the editor in front stays", closing("close all other apps", "com.instagram.basel")[1] == [("close_apps", "Edits")] and "Which app" in closing("close all other apps")[0])
    pick = {"pkg": "com.instagram.basel", "screen": "1 [button] Recents\n2 [button] Close"}
    chose, was = [], q._choose
    q._choose = lambda said, phone, state: chose.append(q.numbers(said)) or "ok"
    for said in ("5 and 6th clip.", "Select 4,5 ,6 clip", "select for, five and six", "choose file number for", "the third one"):
        q.run(said, None, pick)
    q._choose = was
    check("clips counted out loud", chose == [[5, 6], [4, 5, 6], [4, 5, 6], [4], [3, 1]] or chose == [[5, 6], [4, 5, 6], [4, 5, 6], [4], [3]], chose)
    check("typed on Viola's own page: straight to Glide", all(map(q.plain, ("Open Edits", "create a new project on Edits", "எடிட்ஸ் ஓப்பன் பண்ணு"))))
    check("a real question still goes to the chat", not any(map(q.plain, ("open the first mail and summarise it", "what is a new project in Edits and how do I export it later", "hi"))))
    p = Editor("launcher")
    said, asked = run("Create a new project on Edits.", p)
    check("from another app: Edits first", p.page == "gallery" and not asked and p.sent[0]["app"] == "Edits", (said, p.sent))
    p = Editor("launcher")
    said, asked = run("Open Edits, create a new project and choose file number 1, 2 and 6", p)
    got = [(c["x"], c["y"]) for c in p.sent if "x" in c]
    check("three commands in one sentence, all exact, no model", got == [at[0], at[1], at[5]] and p.page == "project" and said == "Files 1, 2 and 6 imported." and not asked, (said, asked, p.sent))
    p = Editor("home")
    said, asked = run("Start a new project, choose clips 2 and 3, then add a transition between them", p)
    check("what comes after them is the model's", p.page == "project" and asked >= 1 and [(c["x"], c["y"]) for c in p.sent if "x" in c][:2] == [at[1], at[2]], (said, asked, p.sent))
    p = Editor("home")
    run("new project with the camera", p)
    check("the camera only when he says so", p.page == "camera")
    for goal in ("Choose file number 1, 2 and 6.", "select 1 2 6", "import files one, two and six", "ஃபைல் நம்பர் 1, 2, 6 சூஸ் பண்ணு", "choose file number 126", "1, 2 and 6", "number 1, 2, 6"):
        p = Editor("gallery")
        said, asked = run(goal, p)
        got = [(c["x"], c["y"]) for c in p.sent if "x" in c]
        check(f"{goal!r}", got == [at[0], at[1], at[5]] and p.page == "project" and said == "Files 1, 2 and 6 imported." and not asked, (said, asked, p.sent))
    p = Editor("chosen")
    p.chosen = {1, 9}
    said, asked = run("only choose 1, 2 and 6", p)
    check("a file chosen before stays chosen", p.chosen == {1, 2, 6, 9}, (said, p.chosen, p.sent))
    p = Editor("gallery")
    p.stuck, q.time = True, type("T", (), {"time": staticmethod(iter(range(0, 900, 2)).__next__), "sleep": staticmethod(lambda s: None)})
    said, asked = run("choose number 2", p)
    q.time = __import__("time")
    check("not called imported while the gallery is open", "still open" in said, said)
    p = Editor("gallery")
    p.send = lambda cmd, timeout=0: {**p._now(), "shot": grid()} if cmd["action"] == "read" else None
    said, asked = run("choose number 2", p)
    check("a phone that doesn't answer isn't called done", "couldn't be chosen" in said, said)
    p = Editor("gallery")
    said, asked = run("choose a video", p)
    check("no number: it asks which one", said == q.WHICH and not p.sent and not asked, (said, p.sent))
    p = Editor("gallery")
    said, asked = run("choose file number 40", p)
    check("a number that isn't there touches nothing", "18 files" in said and not p.sent, (said, p.sent))
    p = Editor("project")
    said, asked = run("select the clip number 2", p)
    check("in a project, choosing a clip is left to the model", asked == 1, (said, asked))


def main() -> None:
    for said, n in {"Play the video.": 2, "please play": 2, "ப்ளே பண்ணு": 2, "Undo that": 3, "redo": 4, "Close.": 1, "close pannu": 1, "add media": 5, "open captions": 7,
                    "Open audio": 6, "select the clip": 8, "கிளிப் செலக்ட் பண்ணு": 8, "split": 12, "press next": 14}.items():
        got = sp.on_screen(said, EDITOR)
        check(f"{said!r} presses {n}", got and got["n"] == n, got)
    for said in ("delete", "Delete this clip", "export", "Export the video", "okay nice", "adjust the colour of this clip", "split the clip where he laughs", "icon at 72 553",
                 "this is the play button", "", "don't play"):
        check(f"{said!r} is left to the model", sp.on_screen(said, EDITOR) is None, sp.on_screen(said, EDITOR))
    check("two buttons with one name are left to the model", sp.on_screen("play", EDITOR + "\n15 [button] Play") is None)
    check("'stop' never presses Play", sp.on_screen("stop", EDITOR) is None and sp.on_screen("pause", EDITOR) is None)
    check("playing: 'stop' presses Pause", sp.on_screen("stop", EDITOR.replace("] Play", "] Pause"))["n"] == 2)
    for said, app in {"Open Edits.": "edits", "எடிட்ஸ் ஓப்பன் பண்ணு": "edits", "open the calculator app": "calculator"}.items():
        check(f"{said!r} opens {app}", (sp.open_named(said) or {}).get("app") == app)
    for said in ("open the first project", "open whatsapp and send hi", "open it", "create a new project"):
        check(f"{said!r} isn't an app", sp.open_named(said) is None, sp.open_named(said))

    p = Phone(EDITOR)
    said, asked = run("Play the video", p)
    check("play: one press, no model", asked == 0 and [c["n"] for c in p.sent] == [2], (said, asked, p.sent))
    p = Phone(EDITOR, error="No element")
    said, asked = run("Play the video", p)
    check("a press that fails goes to the model", asked >= 1 and said == "The model did it", (said, asked))
    p = Phone(EDITOR)
    said, asked = run("Open captions", p)
    check("a panel that doesn't open isn't called done", asked >= 1 and p.sent[0]["n"] == 7, (said, asked, p.sent))
    p = Phone(EDITOR)
    said, asked = run("Undo", p)
    check("undo is pressed once, though the list looks the same", asked == 0 and len(p.sent) == 1, (said, asked, p.sent))
    p = Phone(EDITOR)
    said, asked = run("Delete this clip", p)
    check("delete: a model decides", asked == 1)
    p = Phone(EDITOR)
    said, asked = run("Open Edits", p)
    check("open an app: no model", asked == 0 and p.sent[0]["action"] == "open_app", (said, asked, p.sent))

    p = Phone("1 [button] Edits 1 hour\n2 [button] Edits\n3 [button] Phone", pkg="com.sec.android.app.launcher")
    said, asked = run("Open Edits", p)
    check("home screen: the app opens, not a widget that names it", asked == 0 and p.sent[0].get("app") == "edits", (said, p.sent))
    check("'Open the Edits app on the phone' is the app too", sp.open_named("Open the Edits app on the phone.") == {"action": "open_app", "app": "edits"})
    p = Phone("1 [button] Edits, 1 hour\n2 [button] Phone", pkg="com.sec.android.app.launcher")
    said, asked = run("Open Edits and find my last project please", p, [{"action": "tap", "n": 1}])
    check("the model taps the widget: the app is opened instead", p.sent[0].get("app") == "Edits", (said, p.sent))
    p = Phone(EDITOR.replace("] Captions", "] Captions and text"))
    run("Open spotify", p)
    check("in an app, another app by its name", p.sent[0].get("app") == "spotify", p.sent)

    p = Phone(EDITOR)
    look = [{"action": "look"}, {"actions": [{"action": "tap", "n": 13}, {"action": "done", "summary": "Mirrored"}]}]
    said, asked = run("mirror it", p, look)
    check("a nameless icon: the model looks once", asked == 2 and said == "Mirrored", (said, asked, p.sent))
    p = Phone(EDITOR)
    said, asked = run("mirror it", p)
    check("the next time it is pressed at once", asked == 0 and p.sent[0].get("n") == 13, (said, asked, p.sent))
    p = Phone("1 [button] Home\n2 [button] Profile\n3 [button] (icon at 72 553)")
    said, asked = run("mirror it", p)
    check("not on another page of the app", asked == 1, (said, asked))
    p = Phone(EDITOR, pkg="com.example.other")
    check("not in another app", run("mirror it", p)[1] == 1)
    p = Phone(EDITOR)
    run("mirror this", p, [{"actions": [{"action": "tap", "n": 13}, {"action": "done", "summary": "x"}]}])
    check("a guess without looking isn't remembered", icons.find("com.example.editor", sp.short_words("mirror this"), EDITOR) is None)

    gallery()

    brains.tiers, old = (lambda: {"chatgpt": "paid", "groq": "free"}), brains.tiers
    try:
        os.environ["VIOLA_BIG"] = "chatgpt"
        check("ChatGPT chosen: it gets the big tasks", brains.chain("fast", True)[0].startswith("chatgpt"))
        check("quick ones go to Groq", brains.chain("fast", False)[0].startswith("groq"))
        os.environ["VIOLA_BIG"] = "claude"
        check("Claude chosen: ChatGPT is not used", not any(x.startswith("chatgpt") for x in brains.chain("fast", True) + brains.chain("smart", True)))
    finally:
        brains.tiers = old
        os.environ.pop("VIOLA_BIG", None)
    print("all fine" if not fails else f"{fails} FAILED")
    raise SystemExit(bool(fails))


if __name__ == "__main__":
    main()
