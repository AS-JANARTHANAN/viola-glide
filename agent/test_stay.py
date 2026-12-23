"""One app only, and which links are opened. Offline: made-up windows and a made-up phone.

    python test_stay.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-stay-"), VIOLA_SCREEN_JOBS="0", VIOLA_LISTEN="0")

import viola_local  # noqa: E402,F401  (first: it chooses the local store)
import laptop_screen as pc  # noqa: E402
import links  # noqa: E402
import screen_agent  # noqa: E402
import stay  # noqa: E402

fails = 0


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if not ok else ""), flush=True)


SAID = {
    "stay in Blender": ("in", "blender"), "Only use Chrome.": ("in", "chrome"), "only work in DaVinci Resolve please": ("in", "davinci resolve"), "use only Edits": ("in", "edits"),
    "don't leave Blender": ("in", "blender"), "stay in this app": ("in", stay.HERE), "stay here": ("in", stay.HERE), "please stay in the Word app": ("in", "word"),
    "use all apps": ("free", ""), "You can use all apps again": ("free", ""), "you may use other apps now": ("free", ""), "stop staying in Blender": ("free", ""), "you can leave Blender": ("free", ""),
    # ordinary tasks
    "open Blender": None, "use the blade tool": None, "only use the first clip and then export it, please": None, "work on the intro": None, "close all apps": None, "use a new project": None, "": None,
}
# hwnd -> (program, title), top first
WINDOWS = {1: ("chrome.exe", "Blender tips - Google Chrome"), 2: ("blender.exe", "Lamp.blend - Blender 5.2"), 3: ("blender.exe", "Preferences"), 4: ("explorer.exe", "Blender"),
           5: ("applicationframehost.exe", "Calculator"), 6: ("applicationframehost.exe", "Photos"), 7: ("powershell.exe", "work")}


def windows(front=1):
    """The PC with these windows instead of the real ones."""
    return mock.patch.multiple(pc, window_info=lambda h: WINDOWS.get(h, ("", "")), open_windows=lambda: list(WINDOWS), windows_of=lambda n: [h for h, (e, t) in WINDOWS.items() if n in e or n in t.lower()],
                               real_windows=lambda: list(WINDOWS), class_of=lambda h: "", force_front=mock.Mock(),
                               foreground=lambda: (front, *WINDOWS[front]), is_viola_app=lambda h: False)


def on_the_pc() -> None:
    say = lambda text: stay.answer("laptop", text, pc.kept_app)  # noqa: E731
    shown = lambda h: pc.verdict(*WINDOWS[h]) == ""  # noqa: E731
    with windows(), mock.patch.object(pc.webbrowser, "open") as browser, mock.patch.object(pc.os, "startfile", create=True) as started:
        reader = pc.Reader.__new__(pc.Reader)
        reader.target, reader.mode, reader.auto = 0, "drive", mock.Mock()
        check("nothing is kept at first", shown(1) and shown(2))
        check("the program itself, not a page or a folder with its name", "I stay in" in say("stay in Blender") and stay.programs("laptop") == {"blender.exe"}, stay.programs("laptop"))
        check("all of its windows may be used", shown(2) and shown(3))
        check("no other one is read or touched", not shown(1) and not shown(4) and "SENSITIVE WINDOW" in pc.verdict(*WINDOWS[1]))
        check("it goes back to that app when another is in front", reader._pick() == 2)
        for step, got in {"open another app": reader.open_app("chrome"), "bring one forward": reader.window("front", "chrome"), "minimize one": reader.window("minimize", "chrome"),
                          "close the others": reader.window("close_others", "blender"), "open a link": pc.open_target(url="https://example.com"), "open a file": pc.open_target(path="C:/Windows")}.items():
            check(f"refused: {step}", got and "told me to stay in" in got, got)
        check("and nothing was opened", not browser.called and not started.called)
        check("the app itself may be opened again", reader.open_app("blender") is None and reader.target in (2, 3))
        check("the refusal is told to the user", "stay in" in (pc.rule_refusal(reader.open_app("chrome")) or ""))
        check("all apps again", "all apps again" in say("use all apps") and shown(1) and shown(4))
        check("said twice it doesn't lie", "wasn't kept" in say("use all apps"))
        check("an app that isn't open: open it first", "Open it" in say("stay in Paint") and not stay.where("laptop"))
        check("never a program it may not use", "Open it" in say("stay in powershell") and not stay.where("laptop"))
        check("a Store app is told apart from the others", "I stay in" in say("only use calculator") and shown(5) and not shown(6))
        say("only use Chrome")
        check("in a browser links still open", pc.open_target(url="https://example.com") is None and browser.call_count == 1)
        session = pc.Session.__new__(pc.Session)
        session.ended, session.reader = False, None
        try:
            session.finish("Done.")
        except Exception:  # noqa: BLE001  (the rest of the session isn't there)
            pass
        check("closing Glide ends it", not stay.where("laptop"))


class Phone(screen_agent._Phone):
    """A phone that opens what it is told to."""

    def __init__(self, front: str) -> None:
        self.latest, self.sent, self.path = {"pkg": front, "screen": "1 [button] Play", "state": "running"}, [], None

    def _send(self, action, timeout):
        self.sent.append(action["action"])
        if action["action"] == "open_app":
            self.latest = {**self.latest, "pkg": stay._KNOWN.get(action["app"].lower(), "com.other")}
        return self.latest


def on_the_phone() -> None:
    p = Phone("com.instagram.basel")
    p.send({"action": "read"})
    check("this app, by what is in front", "Edits" in stay.answer("phone", "stay in this app") and stay.programs("phone") == {"com.instagram.basel"})
    check("inside it everything goes on", not p.send({"action": "tap", "n": 1}).get("error") and p.sent[-1] == "tap")
    check("another app isn't opened", "told me to stay" in p.send({"action": "open_app", "app": "WhatsApp"})["error"] and "open_app" not in p.sent)
    check("nor a link", "told me to stay" in p.send({"action": "open_url", "url": "https://example.com"})["error"])
    p.latest = {**p.latest, "pkg": "com.google.android.documentsui"}
    p.send({"action": "read"})
    check("choosing a file belongs to it", not p.send({"action": "tap", "n": 1}).get("error"))
    p.latest = {**p.latest, "pkg": "com.whatsapp"}
    p.send({"action": "read"})
    before = len(p.sent)
    check("another app that came to the front isn't touched", "error" in p.send({"action": "tap", "n": 1}) and len(p.sent) == before)
    check("it may go back", not p.send({"action": "open_app", "app": "Edits"}).get("error") and p.latest["pkg"] == "com.instagram.basel")
    check("the PC isn't kept by it", not stay.where("laptop") and not stay.outside("laptop", "chrome.exe"))
    check("all apps again", "all apps" in stay.answer("phone", "use all apps") and not p.send({"action": "open_app", "app": "WhatsApp"}).get("error"))
    stay.seen("com.sec.android.app.launcher")
    check("the home screen is no app to stay in", "can't tell" in stay.answer("phone", "stay in this app"))
    check("a known app by its name, from anywhere", "CapCut" in stay.answer("phone", "only use CapCut").replace("Capcut", "CapCut") and stay.programs("phone") == {"com.lemon.lvoverseas"})
    p = Phone("com.whatsapp")
    p.send({"action": "read"})
    job = screen_agent.Job(rank=(0, 1), goal="press play", device="phone")
    with mock.patch.object(screen_agent.screen_plan, "at_once", lambda *a: None), mock.patch.object(screen_agent, "_decide", lambda *a: {"action": "done", "summary": "ok"}), \
            mock.patch.object(screen_agent, "_front_gate", lambda *a: ""), mock.patch.object(screen_agent.phone_quick, "run", lambda *a: None):
        said = screen_agent._steps(job, p, p.latest)
    check("a task starts by going back to that app", p.sent.count("open_app") == 1 and said == "ok", (p.sent, said))
    stay.free()


LINKS = {
    "https://example.com": "https://example.com", "http://example.com/a?b=c#d": "http://example.com/a?b=c#d", "example.com/page": "https://example.com/page", "  https://example.com ": "https://example.com",
    "https://www.google.com/search?q=red shoes": "https://www.google.com/search?q=red%20shoes", "https://example.com/%E0%AE%95": "https://example.com/%E0%AE%95", "http://localhost:3000/x": "http://localhost:3000/x",
    "file:///C:/x": "", "javascript:x": "", "ms-settings:privacy": "", "mailto:a@example.com": "", "": "", "report.docx": "", "hello": "", "https://": "", "https://bank.example@evil.example/": "",
    "https://user:word@example.com": "", "https://example.com:0/": "", "https://example.com:/": "", "https://exa%6dple.com": "", "https://a..b.com": "", "https://example.com/\u202egnp.exe": "",
    "https://example.com/%00": "", "https://[::1": "", "https://example.com/" + "a" * 5000: "",
}


if __name__ == "__main__":
    print("what is asked")
    for text, want in SAID.items():
        check(f"\u201c{text}\u201d -> {want}", stay.asked(text) == want, stay.asked(text))
    print("\non the PC")
    on_the_pc()
    print("\non the phone")
    on_the_phone()
    print("\nlinks")
    for url, want in LINKS.items():
        got = links.checked(url)
        check(f"{url[:60]!r} -> {want[:60] or 'refused'!r}", got[0] == want and bool(got[1]) == (not want), got)
    stay.keep("phone", "Edits", {"com.instagram.basel"})
    stay._used["phone"] -= 1700
    was = stay.where("phone"), stay.where("phone")
    stay._used["phone"] -= 1900
    check("the phone is free again after half an hour without a task", was == ("Edits", "Edits") and stay.where("phone") == "" and not stay.programs("phone"), was)
    print("\nthe same cases as the engine's (engine/src/gates.rs)")
    for url, good in json.loads(Path(__file__).with_name("tests_links.json").read_text(encoding="utf-8")).items():
        check(f"{url[:60]!r} is {'opened' if good else 'refused'}", bool(links.checked(url)[0]) == good, links.checked(url))
    print(f"\n{fails} failed")
    sys.exit(bool(fails))
