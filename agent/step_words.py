"""A task, a step and what came of it in a few plain words: for the Glide bar, the list of tasks and the History."""
from __future__ import annotations

import re

_VERBS = {"apply": "Applying", "create": "Creating", "make": "Making", "grade": "Grading", "copy": "Copying", "search": "Searching", "find": "Finding", "look": "Looking up", "open": "Opening", "tap": "Tapping",
          "click": "Clicking", "touch": "Tapping", "press": "Pressing", "scroll": "Scrolling", "type": "Typing",
          "write": "Writing", "check": "Checking", "compare": "Comparing", "order": "Ordering", "buy": "Buying",
          "send": "Sending", "reply": "Replying", "read": "Reading", "play": "Playing", "book": "Booking",
          "go": "Going", "show": "Showing", "fill": "Filling", "add": "Adding", "select": "Selecting",
          "drag": "Dragging", "download": "Downloading", "watch": "Watching", "tell": "Checking", "get": "Getting"}
_PLACES = ("flipkart", "amazon", "google", "youtube", "whatsapp", "gmail", "swiggy", "zomato", "myntra", "meesho",
           "instagram", "linkedin", "maps", "chrome", "settings", "spotify", "github", "notepad", "explorer",
           "drive", "calendar", "photos", "camera")
_FILLER = {"the", "a", "an", "my", "me", "on", "in", "for", "to", "and", "of", "it", "this", "that", "please", "now",
           "screen", "laptop", "phone", "some", "few", "little", "bit", "konjam", "best", "top"}


def short_label(goal: str) -> str:
    """2-3 words for panels and the app: 'Searching Flipkart', 'Tapping link', 'Scrolling'."""
    if goal.startswith("UNDO"):
        return "Undoing"
    words = re.findall(r"[A-Za-z0-9']+", re.sub(r"^\W*(?:(?:please|can|could|would|will|you|now|ok|okay|hey|viola)\b\W*)+", "", goal.lower()))
    verb = next((_VERBS[w] for w in words if w in _VERBS), "")
    nice = {"whatsapp": "WhatsApp", "youtube": "YouTube", "github": "GitHub", "linkedin": "LinkedIn"}
    place = next((nice.get(w, w.capitalize()) for w in words if w in _PLACES), "")
    if place and verb in ("Replying", "Sending", "Typing", "Writing", "Playing", "Watching"):
        place = "on " + place
    if not place:
        rest = [w for w in words if w not in _VERBS and w not in _FILLER and not w.isdigit()
                and not re.fullmatch(r"\d*(st|nd|rd|th)", w)]
        place = rest[0][:1].upper() + rest[0][1:] if rest else ""
    return (f"{verb or 'Working on'} {place}".strip() if (verb or place) else "Working")[:28]



def _step_label(act: dict, screen: dict) -> str:
    """A tiny step name from the action itself (not the model's long reasoning)."""
    kind = act.get("action", "")
    if kind == "tap":
        if act.get("n") is None and (act.get("label") or act.get("name")):
            return f"Tapping {act.get('label') or act['name'].lstrip('~')}"[:32]
        lines = (screen.get("screen") or "").splitlines()
        name = next((ln.split("] ", 1)[-1] for ln in lines if ln.startswith(f"{act.get('n')} [")), "")
        name = " ".join(re.findall(r"[\w₹.']+", name)[:3])
        return f"Tapping {name}".strip()[:32] if name else "Tapping"
    if kind in ("clip", "copy_grade"):
        return f"Opening clip {act.get('to')}"[:32] if kind == "clip" else "Copying the grade"
    if kind == "script":
        said = str(act.get("think") or "").strip()  # each step of a long job names itself
        return said if 0 < len(said) <= 32 else "Working in Blender"
    if kind == "effect":
        return f"Adding {act.get('name') or 'an effect'}"[:32]
    if kind == "tabs":
        return {"close_others": "Closing other tabs", "close": "Closing tabs", "switch": "Switching tab"}.get(
            act.get("do", ""), "Tabs")
    if kind == "open_app":
        return f"Opening {act.get('app', '').capitalize()}"[:32]
    if kind == "window" and act.get("do") == "close_others":
        return "Closing the other programs"
    if kind == "window":
        what = {"minimize": "Minimizing", "maximize": "Maximizing", "show_desktop": "Showing desktop"}.get(
            act.get("do", ""), "Switching to")
        app = "" if act.get("do") == "show_desktop" else act.get("app", "").capitalize()
        return f"{what} {app}".strip()[:32]
    if kind == "open_url":
        host = re.sub(r"^https?://(www\.)?", "", act.get("url", "")).split("/")[0]
        return f"Opening {host}"[:32]
    return {"scroll": "Scrolling", "type": "Typing", "back": "Going back", "wait": "Waiting", "drag": "Dragging", "paint": "Painting", "drag_at": "Dragging", "draw": "Drawing", "zoom": "Looking closer", "set": "Finding the face" if isinstance(act.get("at"), str) else f"Setting {', '.join(act['values'])}"[:32] if isinstance(act.get("values"), dict) else "Setting the value",
            "key": f"Pressing {act.get('keys') or 'keys'}"[:32], "write": "Typing",
            "click_at": f"Clicking {act.get('what') or ''}".strip()[:32], "open_path": "Opening folder", "read": "Reading screen"}.get(kind, kind.capitalize())

_PLAIN = {"undo": "Undone", "redo": "Done again", "set": "Set it", "drag_at": "Moved it", "draw": "Drew it", "back": "Went back", "type": "Typed it", "drag": "Moved it", "key": "Done",
          "open_path": "Opened the folder", "write": "Typed it"}


def _said(act: dict, label: str, ok: bool, why: str) -> str:
    """The result of a command that needed no model, in plain words and only as far as it is true."""
    kind, app = act["action"], (act.get("app") or "").capitalize()
    if not ok:
        if kind == "scroll" and "NOTHING" in why:
            return "It doesn't scroll any further that way."
        return f"That didn't work: {why.replace('CHANGED NOTHING', 'nothing changed').replace('FAILED: ', '')}"
    if kind == "open_app":
        return f"{app} is open."
    if kind == "open_url":
        return f"Opened {re.sub(r'^https?://(www[.])?', '', act['url']).split('/')[0]}."
    if kind == "window" and act.get("do") == "close_others":
        said = why.partition("measured: ")[2]
        return f"{said[:1].upper()}{said[1:]}." if said else "The other programs are closed."
    if kind == "window":
        return {"minimize": f"Minimized {app or 'it'}.", "maximize": f"Maximized {app or 'it'}.",
                "show_desktop": "Showing the desktop."}.get(act.get("do", ""), f"{app} is in front.")
    if kind == "scroll":
        return f"Scrolled {act.get('dir', 'down')}."
    if kind == "script":
        return str(act.get("say") or "It's done in Blender.")
    if kind in ("effect", "clip", "copy_grade"):
        return {"effect": f"Added {act.get('name')}.", "clip": f"Clip {act.get('to')} is open.", "copy_grade": "Copied the look."}[kind]
    return _PLAIN.get(kind, label) + "."



def _in_words(acts: list[dict]) -> str:
    """A live command as a line for the bar and for "what did we do"."""
    out = []
    for a in acts:
        bits = [a.get("action", "").replace("_", " "), *(f"'{str(a[k])[:40]}'" for k in ("on", "text", "keys", "app", "url", "do", "match") if a.get(k))]
        out.append(" ".join(bits) + (f" to {str(a.get('value') or a.get('to'))[:30]}" if a.get("value") or a.get("to") else ""))
    return ", ".join(out)
