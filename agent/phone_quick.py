"""Things a video editor on the phone needs all the time, done at once and without a model: a new project from the gallery, and
"choose file number 1, 2 and 6". The gallery's pictures are only measured here, to find the tiles; they go to no AI provider."""
from __future__ import annotations

import base64
import io
import re
import time

import screen_plan

EDITORS = {"com.instagram.basel": "Edits", "com.lemon.lvoverseas": "CapCut", "com.camerasideas.instashot": "InShot"}
_NAMED = {"edits": "com.instagram.basel", "capcut": "com.lemon.lvoverseas", "cap cut": "com.lemon.lvoverseas", "inshot": "com.camerasideas.instashot"}
_NEW = re.compile(r"\bnew project\b")
_NOT_NEW = re.compile(r"\b(?:name|rename|call|export|delete|and then|after)\b")
_CHOOSE = re.compile(r"\b(?:choose|select|pick|import|add|take|use)\b")
_THING = re.compile(r"\b(?:files?|videos?|photos?|pictures?|images?|clips?|numbers?|media|items?|no)\b")
_WORDS = {w: i for i, group in enumerate((("one", "first", "1st", "onnu", "ஒன்னு", "ஒன்று"), ("two", "second", "2nd", "rendu", "ரெண்டு", "இரண்டு"),
          ("three", "third", "3rd", "moonu", "மூணு", "மூன்று"), ("four", "fourth", "4th", "naalu", "நாலு"), ("five", "fifth", "5th", "anju", "அஞ்சு"),
          ("six", "sixth", "6th", "aaru", "ஆறு"), ("seven", "seventh", "7th", "ezhu", "ஏழு"), ("eight", "eighth", "8th", "ettu", "எட்டு"),
          ("nine", "ninth", "9th", "onbathu", "ஒன்பது"), ("ten", "tenth", "10th", "pathu", "பத்து"), ("eleven", "eleventh"), ("twelve", "twelfth")), 1) for w in group}
_DONE = ("done", "add", "import", "next")
WHICH = "Which one? Count from the top left and say, for example: choose number 1, 2 and 6."


def _buttons(screen: str) -> dict[str, int]:
    out = {}
    for n, name in re.findall(r"(\d+) \[button\] ~?(.+)", screen):
        out.setdefault(name.strip().lower(), int(n))
    return out


def _plain(goal: str) -> str:
    return screen_plan.latin(re.sub(r"[,.!?&:;#]", " ", goal.lower()))


def numbers(said: str) -> list[int]:
    """"file number 1, 2 and 6" -> [1, 2, 6]; "one two six" too."""
    out = []
    for word in said.split():
        if word.isdigit() or word in _WORDS:
            out.append(int(word) if word.isdigit() else _WORDS[word])
    return list(dict.fromkeys(out))


def _alike(said: str) -> str:
    """While files are counted, "for" and "to" beside a number are 4 and 2, misheard: "select for, five and six"."""
    words = re.sub(r"\bone$", "", said).split() if len(said.split()) > 2 and re.search(r"\bthe \w+ one$", said) else said.split()  # "the third one"
    number = [w.isdigit() or w in _WORDS for w in words]
    for i, w in enumerate(words):
        k = i + 2 if words[i + 1:i + 2] == ["and"] else i + 1
        after = k < len(words) and number[k] or i + 1 == len(words) and i > 0
        if w in ("for", "to", "too") and after and (i == 0 or number[i - 1] or _CHOOSE.fullmatch(words[i - 1]) or _THING.fullmatch(words[i - 1])):
            words[i], number[i] = "4" if w == "for" else "2", True
    return " ".join(words)


def _flat(im, box) -> float:
    from PIL import ImageStat

    return ImageStat.Stat(im.crop(box)).stddev[0]


def tiles(shot: str) -> list[tuple[int, int]]:
    """Where to touch every tile of a gallery grid, in reading order, 0 to 1000 across and down: the round mark at its top right.
    Found by the thin even lines between the tiles; [] when the picture has no such grid."""
    from PIL import Image

    im = Image.open(io.BytesIO(base64.b64decode(shot))).convert("L")
    w, h = im.size
    even = [_flat(im, (2, y, w - 2, y + 1)) < 7 for y in range(h)]
    bands, y = [], 0  # (first, last) of every even band across the whole width
    while y < h:
        if even[y]:
            y0 = y
            while y < h and even[y]:
                y += 1
            bands.append((y0, y - 1))
        else:
            y += 1
    best = []
    for across in (3, 4, 2, 5):
        pitch = w / across
        full = [(a + 1, b - 1) for (_, a), (b, _) in zip(bands, bands[1:]) if 0.9 * pitch <= b - a - 1 <= 1.12 * pitch]
        if len(full) < 2:
            continue
        steps = sorted(b[0] - a[0] for a, b in zip(full, full[1:]) if b[0] - a[0] < 1.3 * pitch)
        if not steps:
            continue
        step = steps[len(steps) // 2]  # the rows are evenly spaced: a plain stripe inside a photo doesn't move the ones below
        first = min(a + 1 for _, a in bands if a < full[0][0] and min((full[0][0] - a - 1) % step, step - (full[0][0] - a - 1) % step) <= 3)
        rows = [(y, min(h, y + step)) for y in range(first, h, step) if h - y >= 0.4 * pitch]
        if all(min(_flat(im, (x, full[0][0], x + 1, full[-1][1])) for x in range(int(k * pitch) - 5, int(k * pitch) + 6)) < 30 for k in range(1, across)) and len(rows) * across > len(best):
            best = [(round((k + 0.84) * pitch * 1000 / w), round((top + 0.16 * pitch) * 1000 / h)) for top, _ in rows for k in range(across)]
    return best


def _wait(phone, there, seconds: float = 4.0) -> dict | None:
    """The screen as soon as `there(buttons)` is true, else None."""
    until = time.time() + seconds
    while time.time() < until:
        state = phone.send({"action": "read"}) or {}
        if there(_buttons(state.get("screen") or "")):
            return state
        time.sleep(0.15)
    return None


def _picking(state: dict) -> bool:
    """Is an editor's gallery in front?"""
    screen = str(state.get("screen") or "")
    return str(state.get("pkg") or "") in EDITORS and "play" not in _buttons(screen) and any(x in screen.lower() for x in ("recents", "album", "all photos", "camera roll"))


OPEN = "Your gallery is open. " + WHICH.replace("Which one? ", "")


def _new_project(said: str, phone, state: dict) -> str | None:
    """New project, then Gallery, unless he asks for the camera or a carousel."""
    if _picking(state) and not re.search(r"\b(?:camera|carousel)\b", said):
        return OPEN
    pkg = str(state.get("pkg") or "")
    named = next((p for n, p in _NAMED.items() if re.search(rf"\b{n}\b", said)), "")
    if named and named != pkg or pkg not in EDITORS:
        if not named:
            return None
        state = phone.send({"action": "open_app", "app": EDITORS[named], "note": f"Opening {EDITORS[named]}"}) or {}
        if state.get("error"):
            return str(state["error"])
    has = _buttons(state.get("screen") or "")
    if ("play" in has or "undo" in has) and "close" in has:  # inside a project, which the app has saved already
        if _gone(phone.send({"action": "tap", "n": has["close"], "note": "Closing this project"})):
            return None
        has = {}
    if "gallery" not in has:
        if not has.get("new project") or "undo" in has:
            state = _wait(phone, lambda b: "new project" in b and "undo" not in b)
            if not state:
                return None
            has = _buttons(state["screen"])
        got = phone.send({"action": "tap", "n": has["new project"], "note": "New project"}) or {}
        if got.get("error"):
            return None
        has = _buttons(got.get("screen") or "")
    want = next((x for x in ("camera", "carousel") if re.search(rf"\b{x}\b", said)), "gallery")
    if want not in has:
        state = _wait(phone, lambda b: want in b, 2.5)
        if not state:
            return None
        has = _buttons(state["screen"])
    got = phone.send({"action": "tap", "n": has[want], "note": f"Opening {want}"}) or {}
    if got.get("error"):
        return None
    return OPEN if want == "gallery" else f"The {want} is open."


def _filled(shot: str, at: tuple[int, int]) -> float:
    """How much of a tile's round mark is white: a chosen one is filled, else the photo shows through."""
    from PIL import Image

    im = Image.open(io.BytesIO(base64.b64decode(shot))).convert("L")
    x, y, r = at[0] * im.width // 1000, at[1] * im.height // 1000, max(3, im.width // 55)
    spots = im.crop((x - r, y - r, x + r, y + r)).histogram()
    return sum(spots[205:]) / max(1, sum(spots))


def _undone(before: str, phone, at: list, want: list[int]) -> list[int]:
    """Of the files just touched, those that had been chosen already, so the touch took them out."""
    after = (phone.send({"action": "read", "shot": True, "note": "Checking"}) or {}).get("shot")
    return [n for n in want if _filled(before, at[n - 1]) - _filled(after, at[n - 1]) > 0.3] if after else []


def _gone(got) -> bool:
    return not got or got.get("state") == "ended"


def _choose(said: str, phone, state: dict) -> str | None:
    """Touch the tiles he counted, then the button that brings them in."""
    want = numbers(said)
    got = phone.send({"action": "read", "shot": True, "note": "Finding the files"}) or {}
    at = tiles(got["shot"]) if got.get("shot") else []
    if not at:
        return None
    if not want:
        return WHICH
    if max(want) > len(at) and len(want) == 1 and all(0 < int(c) <= len(at) for c in str(want[0])):
        want = [int(c) for c in str(want[0])]  # "126", as "1, 2, 6" is sometimes written down
    if max(want) > len(at) or min(want) < 1:
        return f"I can see {len(at)} files here. Scroll down for more, then count from the top left again."
    def touch(n: int) -> dict:
        x, y = at[n - 1]
        got = phone.send({"action": "tap", "x": x, "y": y, "label": f"file {n}", "seen": True, "note": f"Choosing file {n}"})
        return {"error": "the phone didn't answer"} if _gone(got) else got
    before, chosen = got["shot"], _ready(_buttons(got.get("screen") or "")) is not None  # some are chosen from before
    todo = list(want)
    while todo:
        n = todo.pop(0)
        got = touch(n)
        if got.get("error"):
            return f"File {n} couldn't be chosen: {got['error']}"
        if not todo and chosen:
            todo, chosen = _undone(before, phone, at, want), False
    names = "File " + str(want[0]) if len(want) == 1 else "Files " + ", ".join(map(str, want[:-1])) + f" and {want[-1]}"
    if re.search(r"\b(?:only|don't|dont|not|without)\b", said):
        return f"{names} chosen."
    if _ready(_buttons(got.get("screen") or "")) is None:
        got = _wait(phone, lambda b: _ready(b) is not None, 2) or {}
    n = _ready(_buttons(got.get("screen") or ""))
    if n is None:
        return f"{names} chosen. I can't see the button that imports them."
    got = phone.send({"action": "tap", "n": n, "note": "Importing"})
    if _gone(got) or got.get("error"):
        return f"{names} chosen, but importing failed: {(got or {}).get('error') or 'the phone did not answer'}"
    until = time.time() + 6
    while _picking(got) and time.time() < until:  # long videos take a moment
        time.sleep(0.3)
        got = phone.send({"action": "read"}) or got
    return f"{names} chosen, and I pressed the button, but the gallery is still open." if _picking(got) else f"{names} imported."


_ALL = re.compile(r"(?:please )?(?:close|clear|quit) (?:everything|(?:all|every)(?: of)?(?: the| my)?(?: (other|remaining|background))?(?: open| recent)? apps?|(?:the )?(other|remaining|background) apps)(?: pannu)?")


def _close_apps(goal: str, phone, state: dict) -> str | None:
    """"Close all the other apps except Edits": in Android's list of recent apps, one after the other."""
    stay = screen_plan.keep_open(goal)
    m = _ALL.fullmatch(_plain(goal).strip())
    if not stay and not m:
        return None
    pkg = str(state.get("pkg") or "")
    if not stay and (m[1] or m[2]):
        stay = str(state.get("app") or "") or EDITORS.get(pkg, "")
        if not stay:
            return "Which app should stay open? Say, for example: close all other apps except Edits."
    names = [x.strip() for x in re.split(r",|&|\band\b", re.sub(r"\b(?:the|app|apps|open)\b", " ", stay)) if x.strip()]
    for _ in range(4):
        got = phone.send({"action": "close_apps", "keep": ",".join(names), "note": "Closing the other apps"}, 25)
        if _gone(got):
            return "The phone didn't answer."
        if got.get("error") != "MORE":
            break
    if got.get("error"):
        return f"I couldn't close them all: {got['error']}" if got["error"] != "MORE" else "I closed many apps; say it again for the rest."
    if not names:
        return "All apps are closed."
    back = phone.send({"action": "open_app", "app": names[0], "note": f"Back to {names[0]}"}) or {}
    return f"Closed the other apps. {' and '.join(x.title() for x in names)} stayed." if not back.get("error") else f"Closed the other apps. {back['error']}"


_ONE = re.compile(r"(?:close|quit|exit|kill|shut)(?: down)? (?:the |my )?([\w+.-]+(?: [\w+.-]+){0,2}?)(?: app)?(?: (?:completely|fully|now|please))*(?: (?:on|in) (?:my |the |this )?(?:phone|mobile))?|"
                  r"([\w+.-]+(?: [\w+.-]+){0,2}?)(?: app)?(?: ah| ahh| ஐ| ஆ)? (?:close|quit|exit)(?: (?:pannu|panni|pannidu|panniru|பண்ணு|பண்ணிடு|பண்ணிரு))?")
_INSIDE = re.compile(r"\b(?:project|clip|video|photo|panel|menu|popup|window|tab|page|chat|keyboard|gallery|tool|it|that|all|other|others|everything|every|and|draft|file|captions?|list|sheet|dialog)\b")


def _close_one(goal: str, phone, state: dict) -> str | None:
    """"Close Edits", "close this app": the app itself, in Android's list of recent apps. None when that is no app: then it is
    something inside the app, and a model finds it."""
    said = " ".join(re.sub(r"^(?:please|okay|ok|hey|glide|now) ", "", _plain(goal).strip()).split())
    m = _ONE.fullmatch(said)
    name = (m[1] or m[2]).strip() if m else ""
    this = bool(re.fullmatch(r"(?:close|quit|exit)(?: down)? (?:the |this |current )?app", said))
    if not this and (not name or _INSIDE.search(name) or screen_plan.on_screen(said, state.get("screen") or "", loose=False)):
        return None
    if this and screen_plan.HOME.search(str(state.get("pkg") or "")):
        return "No app is open."
    got = phone.send({"action": "close_app", "app": "" if this else name, "note": f"Closing {'the app' if this else name.title()}"[:32]}, 20)
    if _gone(got):
        return "The phone didn't answer."
    if (why := got.get("error") or "") in ("NO SUCH APP", "Unknown action"):
        return None
    called = "The app" if this else name.title()
    return f"{called} isn't open." if why == "NOT OPEN" else f"I couldn't close {called}: {why}" if why else f"{called} is closed."


def _ready(has: dict[str, int]) -> int | None:
    """The button that brings the chosen files in."""
    return next((n for x in _DONE for k, n in has.items() if re.match(rf"{x}\b(?! media| audio| text)", k)), None)


def plain(text: str) -> bool:
    """A short phone command that needs no chat model to understand: "open Edits", "create a new project"."""
    said = _plain(text)
    return bool(screen_plan.open_named(text) or len(said.split()) <= 9 and _NEW.search(said) and not _NOT_NEW.search(said))


_PART = re.compile(r"\s*(?:[,;.]\s*(?:and then |then |and )?|\band then |\bthen |\band )\s*(?=(?:please )?(?:open|go to|create|start|make|choose|select|pick|import|add|play|"
                   r"cut|split|trim|put|apply|delete|export|share|set|mute|write|type)\b)", re.I)


def parts(goal: str) -> list[str]:
    """"Open Edits, create a new project and choose file number 1, 2 and 3" -> its three commands, in order."""
    return [p.strip(" ,.;") for p in _PART.split(goal) if p and p.strip(" ,.;")]


def lead(goal: str, phone, state: dict) -> tuple[str, list[str]] | None:
    """A sentence that begins with a new project and files by number: does these exactly, one after another.
    (what is done, the commands that are left), or None when it isn't one or its first part didn't work."""
    left = parts(goal)
    if len(left) < 2:
        return None
    app = next((n for n in _NAMED if re.fullmatch(rf"(?:please )?(?:open|start|go to) (?:the )?{n}(?: app)?", _plain(left[0]).strip())), "")
    if app:
        left = left[1:]
    said = _plain(left[0])
    if not (_NEW.search(said) and not _NOT_NEW.search(said)) or len(said.split()) > 9:
        return None
    if _new_project(f"{said} {app}", phone, state) != OPEN:
        return None
    done, left = "The gallery is open", left[1:]
    said = _alike(_plain(left[0])) if left else ""
    if not left or not (_CHOOSE.search(said) and _THING.search(said) and numbers(said)):
        return done, left
    until = time.time() + 5
    while time.time() < until:  # its pictures come in one by one
        state = phone.send({"action": "read", "shot": True}) or {}
        if _picking(state) and state.get("shot") and len(tiles(state["shot"])) >= min(9, max(numbers(said))):
            break
        time.sleep(0.25)
    got = _choose(said, phone, state)
    return (got, left[1:]) if got and got.endswith("imported.") else (f"{done}. {got or ''}".strip(), left)


def run(goal: str, phone, state: dict) -> str | None:
    """What to say when this did the whole command, None when a model should take it."""
    said = _plain(goal)
    if len(said.split()) > 14:
        return None
    if done := _close_apps(goal, phone, state):
        return done
    if done := _close_one(goal, phone, state):
        return done
    if _NEW.search(said) and not _NOT_NEW.search(said):
        return _new_project(said, phone, state)
    if _picking(state):
        said = _alike(said)
    only = all(w.isdigit() or w in _WORDS or _THING.fullmatch(w) or w in ("and", "the", "pannu", "also", "then", "um", "uh", "okay", "ok", "please") for w in said.split())
    if _picking(state) and (_CHOOSE.search(said) and (_THING.search(said) or numbers(said)) or only and numbers(said)):
        return _choose(said, phone, state)
    return None
