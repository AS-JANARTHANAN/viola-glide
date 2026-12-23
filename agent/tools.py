"""Everything Viola can do, shared by phone calls (viola_agent.py) and chat (viola_brain.py).

Each function returns a short English result for the assistant to explain.
Data lives in JSON files next to this one, so it survives restarts.
"""

import hashlib
import hmac
import json
import os
import re
import time
import uuid
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

import persona

HERE = Path(__file__).parent
IST = timezone(timedelta(hours=5, minutes=30))
REMINDERS = HERE / "reminders.json"  # before 17 Nov; now Firestore (status/<space>/reminders)
PEOPLE = HERE / "people.json"
APPLICATIONS = HERE / "applications.json"  # before 17 Nov; now Firestore (status/<space>/applications)


def _col(name: str):
    """Use account data in Firestore so it follows the user across devices."""
    from wa_tools import _me

    return _me().collection(name)


def reminders_all() -> list[dict]:
    return [{**d.to_dict(), "id": d.id} for d in _col("reminders").get()]


def applications_all() -> list[dict]:
    return [d.to_dict() for d in _col("applications").get() if not d.to_dict().get("removed")]


def _load(path: Path) -> list:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _save(path: Path, items: list) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def now() -> datetime:
    return datetime.now(IST)


def now_text() -> str:
    """Include the current date and time in reminder instructions."""
    return now().strftime("%A %d %B %Y, %I:%M %p (India time, UTC+05:30)")


def greeting() -> str:
    """Use the same clock for greetings and reminders."""
    current = now()
    return persona.greeting(current.hour + current.minute / 60)


def character(where: str) -> str:
    """Keep the same tone across calls, chat and updates."""
    opening = greeting()
    rules = {
        "call": (f'Open with "{opening}" and ask what the caller needs. '
                 "Only when the caller ends the conversation, say goodbye briefly and call end_call."),
        "chat": (f'Use "{opening}" only when the turn note requests a greeting. '
                 "End with the result, without a sign-off."),
        "assistant": (f'Wait for a command. Start the first answer with "{opening}" and answer directly. '
                      "When the caller is done, say goodbye briefly and call end_call."),
        "update": (f'Only the first update of the day gets a greeting ("{opening}"). '
                   "Lead with the result and omit the sign-off."),
    }[where]
    late = now().hour >= 22 or now().hour < 6
    return f"""Be calm, clear and helpful.
- {rules}
- Lead with the answer and key details such as times, counts and amounts. Use one to three short sentences.
  Avoid filler, long apologies and reading lists aloud.
- Mention a relevant conflict or an offline device and offer the next step. Never act on a guess.
  Do only what the user requested. Claim success only when a tool confirms it.
- Explain risks plainly. If you cannot help, say why and offer a safe alternative.
- Keep humour light and rare. Avoid it under stress, during bad news or at anyone's expense.
- If something went wrong, apologise briefly and explain the fix.{" Keep it soft and brief this late." if late else ""}
"""


def _fmt(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%a %d %b, %I:%M %p")


ON_LAPTOP = os.getenv("VIOLA_ON_LAPTOP", "1") != "0"


# --- Task plans: several tasks at once are planned, then done one by one --------------------------

PLAN = HERE / "plan.json"


def make_plan(steps: list[str]) -> str:
    """When the user gives several tasks at once, write them down as a plan before doing any of them.
    Order them: urgent and quick first. Then do them one by one, calling finish_step after each.

    Args:
        steps: The tasks in the order you'll do them, each a short English phrase.
    """
    _save(PLAN, [{"n": n, "step": s, "status": "pending", "result": ""} for n, s in enumerate(steps, 1)])
    return "Plan saved:\n" + "\n".join(f"{n}. {s}" for n, s in enumerate(steps, 1)) + "\nDescribe the plan in one line, then start step 1."


def finish_step(n: int, result: str, done: bool = True) -> str:
    """Record the result of a plan step, then go on to the next one.

    Args:
        n: The step number.
        result: What happened, in a few words.
        done: False if it couldn't be done (say why in result).
    """
    plan = _load(PLAN)
    for s in plan:
        if s["n"] == n:
            s["status"], s["result"] = ("done" if done else "failed"), result
    _save(PLAN, plan)
    left = [s for s in plan if s["status"] == "pending"]
    if left:
        return f"Step {n} recorded. Next: step {left[0]['n']}: {left[0]['step']}."
    summary = "; ".join(f"{s['n']}. {s['step']}: {s['status']} ({s['result']})" for s in plan)
    return f"All steps finished. Give the user a short summary: {summary}"


# --- Security code: required before high-priority actions --------------------------------------

# Recognise spoken numbers in English and Tamil, including groups of digits.
_NUMBER_WORDS = {
    "zero": 0, "oh": 0, "o": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "பூஜ்யம்": 0, "ஜீரோ": 0, "ஒன்று": 1, "ஒண்ணு": 1, "இரண்டு": 2, "ரெண்டு": 2, "மூன்று": 3, "மூணு": 3,
    "நான்கு": 4, "நாலு": 4, "ஐந்து": 5, "அஞ்சு": 5, "ஆறு": 6, "ஏழு": 7, "எட்டு": 8, "ஒன்பது": 9, "பத்து": 10,
    "பத்தொன்பது": 19, "இருபது": 20,
}


def _spoken_to_digits(text: str) -> str:
    """'nineteen twenty' -> '1920', 'one nine two zero' -> '1920', 'twenty one' -> '21'."""
    parts: list[int] = []
    for word in re.findall(r"[\w஀-௿]+", text.lower()):
        n = _NUMBER_WORDS.get(word)
        if n is None:
            if word.isdigit():
                parts.append(-1)  # marker: keep literal digits
                parts.append(int(word))
            continue
        # "twenty" followed by "one" makes 21, not "201".
        if parts and 20 <= parts[-1] <= 90 and parts[-1] % 10 == 0 and 1 <= n <= 9 and (len(parts) < 2 or parts[-2] != -1):
            parts[-1] += n
        else:
            parts.append(n)
    return "".join(str(p) for p in parts if p >= 0)


def check_code(code: str) -> bool:
    stored = os.getenv("VIOLA_SECURITY_CODE_HASH", "")
    if ":" not in stored:
        return False
    salt, digest = stored.split(":", 1)
    candidates = {"".join(ch for ch in code if ch.isdigit()), _spoken_to_digits(code), code.strip()}
    return any(
        c and hmac.compare_digest(hashlib.sha256((salt + c).encode()).hexdigest(), digest) for c in candidates
    )


# --- Reminders ---------------------------------------------------------------------------------

def add_reminder(remind_at: str, about: str, link: str = "") -> str:
    """Schedule a reminder in chat.

    Args:
        remind_at: When to remind the user, ISO 8601 with offset, e.g. 2026-10-31T17:55:00+05:30.
            For a meeting, use 5 minutes before it unless the user says otherwise.
        about: What to remind the user about, in English, e.g. "6 pm meeting with the Acme client".
        link: Optional link to include in the reminder.
    """
    try:
        at = datetime.fromisoformat(remind_at)
    except ValueError:
        return f"Invalid time {remind_at!r}; use ISO format with +05:30."
    if at.tzinfo is None:
        at = at.replace(tzinfo=IST)
    if at <= now():
        return f"{_fmt(at)} is already past (it is {now_text()}). Ask the user for a future time."
    items = reminders_all()
    if any(r["state"] == "pending" and r["at"] == at.isoformat() and r["about"] == about for r in items):
        return f"Already set: reminder at {_fmt(at)} about: {about}."
    _col("reminders").document(uuid.uuid4().hex[:6]).set(
        {"at": at.isoformat(), "about": about, "link": link, "state": "pending", "created": now().isoformat()})
    return f"Reminder set for {_fmt(at)} about: {about}."


def list_reminders() -> str:
    """List upcoming reminders."""
    pending = sorted((r for r in reminders_all() if r["state"] == "pending"), key=lambda r: r["at"])
    if not pending:
        return "No upcoming reminders."
    return "; ".join(f"[{r['id']}] {_fmt(datetime.fromisoformat(r['at']))}: {r['about']}" for r in pending)


def cancel_reminder(reminder_id: str) -> str:
    """Cancel a reminder by its id (from list_reminders)."""
    ref = _col("reminders").document(reminder_id)
    r = ref.get().to_dict()
    if r and r["state"] == "pending":
        ref.update({"state": "cancelled"})
        return f"Cancelled: {r['about']}."
    return f"No pending reminder {reminder_id}."


def due_reminders() -> list[dict]:
    """Pending reminders whose time has come; marks them fired. Used by viola_brain.py."""
    # The brain checks every few seconds: read the pending ones from a live listener, not a query each time
    # (that would be ~30,000 Firestore reads a day).
    if _PENDING is None:
        _watch_reminders()
    due = []
    for rid, r in list((_PENDING or {}).items()):
        if datetime.fromisoformat(r["at"]) <= now():
            _PENDING.pop(rid, None)
            _col("reminders").document(rid).update({"state": "fired"})
            due.append({**r, "id": rid})
    return due


_PENDING: dict | None = None


def _watch_reminders() -> None:
    from store import firestore

    global _PENDING
    _PENDING = {}

    def on_change(docs, changes, _t) -> None:
        for ch in changes:
            if ch.type.name == "REMOVED":
                _PENDING.pop(ch.document.id, None)
            else:
                _PENDING[ch.document.id] = ch.document.to_dict()

    _col("reminders").where(filter=firestore.FieldFilter("state", "==", "pending")).on_snapshot(on_change)
    time.sleep(2)  # first snapshot


# --- People Viola has met ----------------------------------------------------------------------

# Stored in Firestore (status/<topic>/people/<name>) so they survive a move to a server.
PERSON_FIELDS = {
    "relation": "how they know the user",
    "nickname": "what the user calls them",
    "native": "home town",
    "known_for": "how long they've known the user",
    "how_met": "how they met",
    "work_or_study": "work or study",
    "birthday": "birthday",
    "likes": "likes",
    "phone": "phone",
}


def _people():
    from wa_tools import _me

    return _me().collection("people")


def _person_id(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())[:60] or "unknown"


def _all_people() -> list[dict]:
    # "removed" is set from the app (Firestore rules don't allow deletes).
    return [p for p in (d.to_dict() for d in _people().get()) if not p.get("removed")]


def save_person(
    name: str, relation: str = "", nickname: str = "", native: str = "", known_for: str = "", how_met: str = "",
    work_or_study: str = "", birthday: str = "", likes: str = "", phone: str = "", details: str = "",
) -> str:
    """Remember someone the user knows (e.g. a friend you chatted with), only after they said it's OK to save.
    Fill what you learned; empty fields keep what was already known. Call again as you learn more.

    Args:
        name: Their name.
        relation: How they know the user, e.g. "college friend", "cousin", "colleague at Acme".
        nickname: What the user calls them, if different.
        native: Their home town / native place.
        known_for: How long they've known the user, e.g. "8 years, since 6th std".
        how_met: How they met the user, e.g. "same school", "hostel roommates".
        work_or_study: What they do now.
        birthday: Day and month, e.g. "14 March".
        likes: Interests, food, teams, anything they enjoy.
        phone: Only if they offered it themselves.
        details: Anything else worth remembering.
    """
    from store import firestore

    ref = _people().document(_person_id(name))
    old = ref.get().to_dict() or {}
    if old.get("removed"):  # removed in the app: start over
        old = {}
    given = dict(relation=relation, nickname=nickname, native=native, known_for=known_for, how_met=how_met,
                 work_or_study=work_or_study, birthday=birthday, likes=likes, phone=phone)
    data = {k: v.strip() for k, v in given.items() if v and v.strip()}
    data["name"] = old.get("name") or name.strip()
    if details.strip():
        data["details"] = f"{old.get('details', '')}; {details.strip()}".strip("; ")
    data["updated"] = firestore.SERVER_TIMESTAMP
    data["removed"] = False
    if not old:
        data["met"] = firestore.SERVER_TIMESTAMP
    ref.set(data, merge=bool(old))
    missing = [label for k, label in PERSON_FIELDS.items() if not old.get(k) and k not in data and k not in ("phone", "nickname")]
    return f"Saved {name}." + (f" Still unknown: {', '.join(missing)}." if missing else "")


def _describe_person(p: dict) -> str:
    known = "; ".join(f"{label}: {p[k]}" for k, label in PERSON_FIELDS.items() if p.get(k))
    return f"{p['name']} ({known}{'; ' + p['details'] if p.get('details') else ''})"


def find_person(name: str) -> str:
    """Look up saved details about someone by name or nickname."""
    n = _person_id(name)
    hits = [p for p in _all_people() if n and (n in _person_id(p.get("name", "")) or n in _person_id(p.get("nickname", "")))]
    if not hits:
        return f"I don't know anyone called {name} yet."
    return "\n".join(map(_describe_person, hits))


def people_summary() -> str:
    try:
        people = _all_people()
    except Exception:
        return "unknown right now"
    return ", ".join(f"{p['name']} ({p.get('relation') or 'friend'})" for p in people) or "nobody yet"


# --- Job applications --------------------------------------------------------------------------

def add_application(company: str, role: str = "", email_hint: str = "") -> str:
    """Track a job application so the user can review it later.

    Args:
        company: Company name, e.g. "Mastercard".
        role: The role applied for.
        email_hint: Sender domain or recruiter address if known, e.g. "mastercard.com".
    """
    _col("applications").add({"company": company, "role": role, "email_hint": email_hint,
                              "applied": now().date().isoformat()})
    return f"Tracking the application to {company}{f' for {role}' if role else ''}."


def list_applications() -> str:
    """List job applications."""
    apps = applications_all()
    return "; ".join(f"{a['company']} ({a['role'] or 'role not given'}, applied {a['applied']})" for a in apps) or "No applications tracked."


# --- Laptop ------------------------------------------------------------------------------------

def open_on_laptop(url: str) -> str:
    """Open a link (meeting, mail, website) in the browser on the laptop.

    Args:
        url: The full link, starting with https://.
    """
    if not url.startswith(("https://", "http://")):
        return "Only web links can be opened."
    if not ON_LAPTOP:  # Viola is on the server: the laptop helper (laptop_daemon.py) opens it
        import assistant_tools

        return assistant_tools.open_on_laptop(url)
    webbrowser.open(url)
    return f"Opened {url} on the laptop."
