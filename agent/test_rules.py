"""What Glide never touches, what it says when something fails, and the small helpers under both. Offline.

    python test_rules.py
"""
from __future__ import annotations

import array
import io
import os
import sys
import tempfile
import time
import wave
from types import SimpleNamespace as Thing
from unittest import mock

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-rules-"), VIOLA_SCREEN_JOBS="0", VIOLA_LISTEN="0")

import viola_local  # noqa: E402  (first: it chooses the local store)
import app_tips  # noqa: E402
import brains  # noqa: E402
import hear  # noqa: E402
import installed_apps  # noqa: E402
import laptop_screen as pc  # noqa: E402
import models  # noqa: E402
import modes  # noqa: E402
import oai_tools  # noqa: E402
import persona  # noqa: E402
import screen_agent  # noqa: E402
import screen_eye as eye  # noqa: E402
import screen_text as words  # noqa: E402
import wa_tools  # noqa: E402

fails = 0


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if not ok else ""), flush=True)


def table(title: str, ask, rows: dict) -> None:
    print(f"\n{title}")
    for given, want in rows.items():
        got = ask(*given) if isinstance(given, tuple) else ask(given)
        check(f"{given!r} -> {want!r}", got == want, repr(got))


def windows() -> None:
    kind = lambda exe, title: pc.verdict(exe, title).split(" ")[0]  # noqa: E731
    pc.UNLOCKED.clear()
    table("windows that are left alone", kind, {
        ("chrome.exe", "News"): "", ("winword.exe", "Letter.docx"): "", ("powershell.exe", "x"): "BLOCKED:", ("regedit.exe", "x"): "BLOCKED:", ("systemsettings.exe", ""): "BLOCKED:",
        ("bitwarden.exe", ""): "SENSITIVE", ("consent.exe", ""): "SENSITIVE", ("chrome.exe", "Sign in - Shop"): "SENSITIVE", ("chrome.exe", "New Incognito tab"): "SENSITIVE",
        ("msedge.exe", "My Bank"): "SENSITIVE", ("chrome.exe", "Google Pay"): "SENSITIVE", ("chrome.exe", "Riverbank walks"): "", ("chrome.exe", None): "",
    })
    pc.UNLOCKED.add("code.exe")
    pc.UNLOCK_USED[0] = time.time()
    check("an app the user unlocked may be used", pc.verdict("code.exe", "main.py") == "")
    check("a password page in it still not", pc.verdict("code.exe", "Password reset") != "")
    check("the others stay locked", pc.verdict("regedit.exe", "") != "")
    pc.UNLOCK_USED[0] = time.time() - pc.UNLOCK_SECONDS - 1
    check("it locks itself again after a while", pc.verdict("code.exe", "main.py") != "" and not pc.UNLOCKED)
    check("unlock by its everyday name", pc.unlock_names("VS Code") == {"code.exe"} == pc.unlock_names("code.exe") and "pwsh.exe" in pc.unlock_names("PowerShell"))
    check("an unknown name unlocks nothing", pc.unlock_names("Paint") == set() == pc.unlock_names(""))
    check("password managers can't be unlocked at all", not pc.unlock_names("everything") & pc.SENSITIVE_APPS and pc.unlock_names("bitwarden") == set())
    check("programs, scripts and other links aren't opened", "Only web links" in pc.open_target(url="file:///C:/x") and "Only web links" in pc.open_target(url="javascript:x"))
    with tempfile.TemporaryDirectory() as d, mock.patch.object(pc.os, "startfile", create=True) as opened:
        for name in ("a.exe", "b.ps1", "c.LNK", "d.py", "e.reg"):
            open(os.path.join(d, name), "w").close()
            check(f"{name} isn't started", "never starts" in pc.open_target(path=os.path.join(d, name)))
        check("a missing file is said", "Not found" in pc.open_target(path=os.path.join(d, "none.txt")) and not opened.called)
        open(os.path.join(d, "list.txt"), "w").close()
        check("a document is opened", pc.open_target(path=os.path.join(d, "list.txt")) is None and opened.call_count == 1)


def keys() -> None:
    table("keys", pc.key_sequence, {
        "enter": "{Enter}", "ctrl+z": "{Ctrl}z", "Ctrl + Shift + Z": "{Ctrl}{Shift}z", "space": "{Space}", "f5": "{F5}", "shift+tab": "{Shift}{Tab}", "ctrl++": "{Ctrl}{Add}",
        "alt+left": "{Alt}{Left}", "b": "b",
    })
    for never in ("", "alt+f4", "Alt + F4", "ctrl+alt+delete", "shift+delete", "ctrl+shift+n", "f12", "win+r", "super+l", "ctrl+enter+x", "f99", "hello", "{", "ctrl+}", "é"):
        check(f"never pressed: {never!r}", pc.key_sequence(never).startswith("Refused"), pc.key_sequence(never))
    table("a refusal in the user's words", pc.rule_refusal, {
        "Refused: that is a payment option (never)": "payments are never done by Viola.", "Refused: the element moved, look again": None, "It didn't work": None, "": None, None: None,
        "Refused: this window is private": "that window is private (passwords, banking or private browsing).",
    })


def names() -> None:
    table("names without their extras", pc.plain_name, {"Save (Ctrl+S)": "save", "The Design Tab": "design", "Play button": "play", "Button": "button", "": "", "100%": "100%"})
    table("how well a name fits", pc.name_score, {
        ("save", "Save (Ctrl+S)"): 4.0, ("save", "Save as"): 3.0, ("save", "Quick save"): 2.0, ("color page", "Page of color"): 1.5, ("save", "Saver"): 0.0, ("", "Save"): 0.0, ("save", ""): 0.0,
    })
    table("two of one name are told apart by their place", lambda *r: pc.where_words(list(r)), {
        ((0, 0, 9, 9), (0, 90, 9, 99)): ["The top one", "The bottom one"], ((90, 0, 99, 9), (0, 0, 9, 9)): ["The right one", "The left one"],
        ((0, 90, 9, 99), (0, 0, 9, 9), (0, 40, 9, 49)): ["The third one", "The first one", "The second one"],
    })
    table("a name for a button without one", lambda *a: eye.hint_of(*a), {
        ("Play the clip", "x"): "Play the clip", ("", "main.bar.btnSafeArea"): "~Safe Area", ("", ""): "", ("", "radix-12"): "", ("", "a81f9c3e7d"): "", (None, None): "",
    })
    table("which shell is this", lambda *a: eye.terminal_kind(*a), {
        ("Windows PowerShell", ""): "PowerShell", ("x", "PS C:\\work> "): "PowerShell", ("x", "C:\\work>"): "Command Prompt", ("x", "me@pc:~$ ls"): "a Linux or Git Bash shell", ("x", "hello"): "a terminal",
    })
    table("what it is doing", lambda t: eye.terminal_state("", t), {"PS C:\\work> ": "idle at its prompt", "Overwrite? (y/n)": "waiting for his answer", "Thinking": "working now", "hello": ""})
    table("a short name for a task", screen_agent.short_label, {"please open YouTube": "Opening YouTube", "scroll down": "Scrolling Down", "UNDO that": "Undoing", "": "Working"})
    check("never longer than its place", all(len(screen_agent.short_label(g)) <= 28 for g in ("open supercalifragilisticexpialidocious", "make " * 40)))
    check("undo tells what was done, newest first", "1) second; 2) first" in _undo(["first", "second"]) and "nothing recorded" in _undo([]))
    check("undo never sends or deletes", "Never send, delete, buy" in _undo(["x"]))


def _undo(done: list[str]) -> str:
    with mock.patch.dict(screen_agent._history, {"laptop": done}):
        return screen_agent.undo_goal("laptop")


def text() -> None:
    table("a space where one belongs", words.spaced, {("Dear team,", "hello"): " hello", ("Dear ", "hello"): "hello", ("", "hello"): "hello", ("(", "hello"): "hello", ("word", "."): ".", ("x", ""): ""})
    table("line ends and hidden signs", words.norm, {"a\r\nb\r\n": "a\nb", "a\u00a0b\u200b": "a b", "": "", None: ""})
    table("curly quotes", words.flat, {"\u201cit\u2019s\u201d \u2014 yes": "\"it's\" - yes"})
    for a, b in (("abc", "abXc"), ("aaa", "aa"), ("", "new"), ("old", ""), ("same", "same"), ("one two", "one 2 two"), ("\u0b95\u0bbe", "\u0b95\u0bbf")):
        at, gone, came = words.splice(a, b)
        check(f"splice turns {a!r} into {b!r}", a[:at] + came + a[at + len(gone):] == b)
    find = words.Editor._find if hasattr(words, "Editor") else next(v for v in vars(words).values() if hasattr(v, "_find"))._find
    check("the last of several is meant", find("one two one", "one") == (8, "one"))
    check("whatever the case", find("Hello World", "world") == (6, "World"))
    check("a word that isn't there changes nothing", str(find("Hello", "bye")).startswith("Refused"))


def errors() -> None:
    with mock.patch.object(viola_local.brains, "tiers", lambda: {"groq": "free"}):
        for error, want in (("groq: 429 Rate limit reached, tokens per day", "for today"), ("groq: 429 Rate limit reached", "for the moment"), ("gemini: 401 API key not valid", "Check it in Settings"),
                            ("openai: 429 insufficient_quota", "no credit left"), ("chatgpt: 429 limit", "ChatGPT plan's limit"), ("gemini: connect timeout", "internet connection"), ("something odd", "try again")):
            got = viola_local.plain_error(error)
            check(f"\u201c{error}\u201d: {want}", want in got and "429" not in got and "http" not in got, got)
    with mock.patch.object(viola_local.brains, "tiers", lambda: {}):
        check("no key at all", "no working key" in viola_local.plain_error("anything"))
    table("the name of a chat", viola_local._title, {"open  Chrome,": "open Chrome", "": "Glide", "a b c d e f g h i j": "a b c d e f g h"})
    print("\nhow long a model rests")
    for error, want in (("429 Please try again in 2.5s.", 2.5), ("429 try again in 1m30s", 90), ("429 try again in 500ms", 0.5), ('429 "retryDelay": "41s"', 41), ("429 slow down", 30),
                        ("429 tokens per day", 3600), ("404 no such model", 600), ("503 overloaded", 20), ("429 see https://x.example/billing", 30)):
        got = brains._pause("test:rest", error)
        check(f"\u201c{error}\u201d: {want} s", got == want, got)
    check("and it is really left alone", 0 < brains.wait_for("test:rest") <= 31 and brains.wait_for("test:other") == 0.0)
    table("a short wait that is worth it", oai_tools._short_wait, {"try again in 500ms": 0.7, "try again in 2s": 2.2, "try again in 9s": None, "try again in 1s (TPD)": None, "no": None})


def model_choice() -> None:
    models._COOL.clear()
    models.failed("a", "429 PerDay")
    models.failed("b", "429 retryDelay: 35s")
    check("a model at its limit is skipped", models.usable(["a", "b", "c"]) == ["c"] and models.ready("c") and not models.ready("a"))
    check("if all rest, the one that is back first", models.usable(["a", "b"]) == ["b"])
    models.failed("d", "400 bad request")
    check("a mistake of ours is no reason to skip a model", models.ready("d"))
    check("overloaded, or our own limit", models.overloaded("503 high demand") and models.overloaded("Timed out") and not models.overloaded("429 quota"))
    models._COOL.clear()
    check("all ready again", models.status() == "all ready")
    table("provider and model", oai_tools.split, {"groq:openai/gpt-oss-120b": ("groq", "openai/gpt-oss-120b"), "gemini-3-flash": ("gemini", "gemini-3-flash"), "odd:name": ("gemini", "odd:name"), "ollama:qwen:7b": ("ollama", "qwen:7b")})
    said = brains._said
    check("Gemini's words, without its thoughts", said("gemini", {"candidates": [{"content": {"parts": [{"text": "hm", "thought": True}, {"text": "yes"}]}}]}) == "yes")
    check("Claude's words", said("anthropic", {"content": [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": "yes"}]}) == "yes")
    check("everybody else's", said("groq", {"choices": [{"message": {"content": "yes"}}]}) == "yes")
    check("an empty answer never crashes", all(said(p, d) == "" for p in ("gemini", "anthropic", "groq") for d in ({}, {"candidates": []}, {"content": None}, {"choices": []}, {"choices": [{"message": {"content": None}}]})))
    body = {"model": "x", "reasoning_effort": "low", "generationConfig": {"thinkingConfig": {}, "maxOutputTokens": 5}}
    check("a parameter that is refused is found", brains._fits("Unsupported: reasoning_effort", body, set()) == "reasoning_effort" and brains._fits("thinking level is not supported", body, set()) == "thinkingConfig")
    check("but not one we never sent, nor the same twice", brains._fits("response_format", body, set()) is None and brains._fits("reasoning_effort", body, {"reasoning_effort"}) is None)
    less = brains._without(body, {"thinkingConfig", "reasoning_effort"})
    check("sent again without it, the rest untouched", less == {"model": "x", "generationConfig": {"maxOutputTokens": 5}} and "reasoning_effort" in body)
    on = lambda **k: [Thing(provider=p, state=s) for p, s in k.items()]  # noqa: E731
    check("no key, no plan", modes.choose([]).mode == "none" and modes.choose(on(gemini="invalid")).mode == "none")
    check("paid comes before free", modes.choose(on(gemini="free", openai="paid")).mode == "paid" and modes.choose(on(gemini="free")).mode == "free")
    check("only Ollama: offline", modes.choose(on(ollama="local")).mode == "offline")
    check("words as tools need them", oai_tools._schema({"type": "OBJECT", "properties": {"n": {"type": "INTEGER", "nullable": True}}, "title": "x"}) == {"type": "object", "properties": {"n": {"type": ["integer", "null"]}}})
    check("how alike two directions are", oai_tools._cos([1, 0], [2, 0]) == 1.0 and oai_tools._cos([1, 0], [0, 1]) == 0.0 and oai_tools._cos([0, 0], [1, 1]) == 0.0)


def sound() -> None:
    import math

    tone = lambda high: array.array("h", (int(high * math.sin(i / 9)) for i in range(16000))).tobytes()  # noqa: E731
    top = lambda s: max(map(abs, array.array("h", s)))  # noqa: E731
    check("a soft voice is made louder", 14000 < top(hear.louder(tone(1000))) <= 32767, top(hear.louder(tone(1000))))
    check("a loud one stays as it is", hear.louder(tone(20000)) == tone(20000))
    check("a whisper at most twenty times", top(hear.louder(tone(100))) <= 2000)
    check("silence and nothing never crash", hear.louder(b"") == b"" and hear.louder(b"\0") == b"\0" and top(hear.louder(bytes(2000))) == 0)
    with wave.open(io.BytesIO(hear.as_wav(tone(1000)))) as w:
        check("a proper WAV file", (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, hear.RATE, 16000))
    print("\nwhat was written down")
    ear = lambda text, **more: brains._written({"text": text, "language": "english", **more})  # noqa: E731
    for text, want in (("Open Chrome.", "Open Chrome."), ("Thank you.", ""), ("Thanks for watching!", ""), ("...", ""), ("", ""), ("Play it. Play it.", "Play it."), ("thank you card", "thank you card")):
        check(f"\u201c{text}\u201d -> \u201c{want}\u201d", ear(text) == want, ear(text))
    check("words made up out of noise are dropped", ear("Open it", segments=[{"no_speech_prob": 0.9, "avg_logprob": -1.2}]) == "")
    check("clear words are kept", ear("Open it", segments=[{"no_speech_prob": 0.1, "avg_logprob": -0.2}]) == "Open it")

    def which(said, language, sure=-0.9):
        with mock.patch.dict(brains.heard, {"language": language, "sure": sure}):
            return brains._which(said)
    check("English stays", which("Open it", "english") == "" and which("Open it", "") == "")
    check("Tamil letters, or what is taken for Hindi: Tamil", which("\u0ba4\u0bbf\u0bb1", "hindi") == "ta" == which("\u0924\u093f", "hindi"))
    check("any other language: English again", which("Abre esto", "spanish") == "en")
    check("good English under a wrong label stays", which("Open it", "welsh", -0.2) == "")


def people() -> None:
    table("names and numbers compared", wa_tools._norm, {"+91 98765 43210": "9876543210", "98765-43210": "9876543210", "Dr. Asha K": "drashak", "Flat 12": "flat12", "": ""})
    match = lambda who, *there: wa_tools._matches_contact(who, list(there))  # noqa: E731
    check("the same person, written another way", match("+91 9876543210", "98765 43210") and match("Asha Kumar", "asha"))
    check("not somebody whose name contains it", not match("Sha", "Asha") and not match("Al", "Alan") and not match("", "Asha"))
    offered = [{"name": "Asha K", "number": "9000000001"}, {"name": "Asha M", "number": "9000000002"}]
    doc = mock.Mock()
    doc.get.return_value.to_dict.return_value = {}
    with mock.patch.object(wa_tools, "_contacts_doc", lambda: doc):
        with mock.patch.object(wa_tools, "find_contacts", lambda name: offered):
            who, why = wa_tools.resolve_contact("Asha")
            check("two that fit: it asks, never guesses", who is None and why.startswith("AMBIGUOUS") and "9000000001" not in why, why)
        with mock.patch.object(wa_tools, "find_contacts", lambda name: offered[:1]):
            check("one that fits is taken", wa_tools.resolve_contact("Asha")[0] == offered[0])
        with mock.patch.object(wa_tools, "find_contacts", lambda name: []):
            check("nobody fits: said so", "No contact" in wa_tools.resolve_contact("Zed")[1])
        check("a number needs no name", wa_tools.resolve_contact("98765 43210")[0]["number"] == "98765 43210")
    table("typing needs no check, sending does", wa_tools.routine, {
        "type hello": True, "add a line": True, 'type "send me the bank code"': True, "type hello and send it": False, "read my messages": False, "paste it and press enter": False, "": False,
    })
    with mock.patch.object(persona, "ADDRESS", ""):
        table("good day", lambda h: persona.greeting(h).split()[-1], {5: "morning", 11.9: "morning", 12: "afternoon", 16.5: "evening", 23: "evening", 2: "evening"})
    apps = [("Google Chrome", "c"), ("Chrome Remote Desktop", "r"), ("DaVinci Resolve", "d"), ("Notepad++", "n")]
    with mock.patch.object(installed_apps, "refresh", lambda force=False: apps):
        table("the program that is meant", lambda s: (installed_apps.find(s) or ("",))[0], {
            "google chrome": "Google Chrome", "chrome remote": "Chrome Remote Desktop", "davinci": "DaVinci Resolve", "davinciresolve": "DaVinci Resolve", "blender": "", "": "",
        })
        check("a near name is offered", "DaVinci Resolve" in installed_apps.near("davinci resolv"))
    with tempfile.TemporaryDirectory() as d, mock.patch.object(app_tips, "FILE", app_tips.FILE.__class__(d) / "tips.json"):
        here = {"pkg": "Blender.exe"}
        check("a tip is kept for its app", app_tips.keep(here, "Press N to open the side panel") and app_tips.of({"pkg": "blender.exe"}) == ["Press N to open the side panel"])
        check("not for another, not without an app, not a scrap", app_tips.of({"pkg": "x"}) == [] and not app_tips.keep({}, "Press N to open it") and not app_tips.keep(here, "short"))
        for i in range(40):
            app_tips.keep(here, f"A useful thing number {i}")
        check("only the newest ones stay", len(app_tips.of(here)) == app_tips.MOST and app_tips.of(here)[-1].endswith("39"))
        app_tips.FILE.write_text("[broken", encoding="utf-8")
        check("a damaged file counts as empty", app_tips.of(here) == [])


if __name__ == "__main__":
    for part in (windows, keys, names, text, errors, model_choice, sound, people):
        print(f"\n--- {part.__name__}")
        part()
    print(f"\n{fails} failed")
    sys.exit(bool(fails))
