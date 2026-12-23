"""Viola's WhatsApp tools. The phone does the work (WhatsAppListener.kt in the app): it writes incoming
WhatsApp notifications to Firestore and sends replies through the notification's Reply action.

Both reading and sending need the user's security code; callers pass `unlocked`.
"""

import os
import re
import time
from datetime import datetime
from threading import Lock

from store import firestore, is_local

import persona
import sync_paths
_FIREBASE_LOCK = Lock()

LOCKED = "Locked: ask the user for the security code first."


def database():
    """Open the local store or initialize Firebase once on first use."""
    if is_local():
        return firestore.client()

    import firebase_admin
    from firebase_admin import credentials

    with _FIREBASE_LOCK:
        try:
            firebase_admin.get_app()
        except ValueError:
            path = os.getenv("FIREBASE_SERVICE_ACCOUNT")
            firebase_admin.initialize_app(credentials.Certificate(path) if path else None)
    return firestore.client()


def _me():
    topic = os.environ["VIOLA_PUSH_TOPIC"]
    return database().collection("status").document(topic)


def _phone():
    """The phone Viola works through: the most recently used device. Each phone has its own command queue
    (devices/<id>/commands, devices/<id>/wa_outbox), so an old phone still signed in never acts for the user."""
    import devices

    pid, _ = devices._pick("phone")
    return _me().collection("devices").document(pid or "phone")


def commands():
    if sync_paths.enabled():
        return sync_paths.Device(sync_paths.endpoint(), _phone().id)
    return _phone().collection("commands")


def read_whatsapp(unlocked: bool, chat: str = "", limit: int = 10) -> str:
    """WhatsApp messages that came as notifications, newest last; optionally only from one chat.
    (Reading whole chats through Accessibility was removed: UPI apps block payments while any sideloaded app
    has Accessibility on.)"""
    if not unlocked:
        return LOCKED
    return _notified(chat, limit)


def _notified(chat: str, limit: int) -> str:
    """Messages Viola saw arrive as notifications."""
    docs = _me().collection("whatsapp").order_by("at", direction=firestore.Query.DESCENDING).limit(60).get()
    msgs = [d.to_dict() for d in docs if d.to_dict().get("chat") != "WhatsApp"]  # its own status notices
    if chat:
        msgs = [m for m in msgs if chat.lower() in m.get("chat", "").lower() or chat.lower() in m.get("sender", "").lower()]
    if not msgs:
        return f"No recent WhatsApp notifications{' from ' + chat if chat else ''}."
    lines = []
    for m in reversed(msgs[:limit]):
        when = m["at"].astimezone().strftime("%I:%M %p") if m.get("at") else ""
        who = f"{m['sender']} in {m['chat']}" if m.get("group") else m["chat"]
        lines.append(f"{when} {who}: {m['text']}")
    return "\n".join(lines)


def whatsapp_chats() -> list[str]:
    """Chats that messaged recently (names only; safe to show without the code)."""
    docs = _me().collection("whatsapp").order_by("at", direction=firestore.Query.DESCENDING).limit(60).get()
    seen: list[str] = []
    for d in docs:
        c = d.to_dict().get("chat", "")
        if c and c != "WhatsApp" and c not in seen:
            seen.append(c)
    return seen


def _norm(name: str) -> str:
    """Compare phone numbers by the last ten digits and names by letters and digits."""
    digits = "".join(ch for ch in name if ch.isdigit())
    if len(digits) >= 10 and len(digits) >= len(name.replace(" ", "")) - 3:
        return digits[-10:]
    return "".join(ch for ch in name.lower() if ch.isalnum())


def _matches_contact(contact: str, names: list[str]) -> bool:
    c = _norm(contact)
    if len(c) < 3:
        return False
    # Match a name or prefix, never a name embedded in another contact.
    for f in map(_norm, names):
        if f == c or (len(f) >= 3 and (c.startswith(f) or f.startswith(c))):
            return True
    return False


def _replies(fields: dict, fingerprint_timeout: float | None = None):
    """Keep the phone's existing polling windows and fingerprint expiry."""
    target = commands()
    if sync_paths.enabled():
        timeout = 12 if fingerprint_timeout is None else fingerprint_timeout
        if answer := target.request(fields, timeout):
            yield answer
        return
    ref = target.add({**fields, "state": "pending", "at": firestore.SERVER_TIMESTAMP})[1]
    if fingerprint_timeout is not None:
        end = time.time() + fingerprint_timeout
        while time.time() < end:
            time.sleep(0.6)
            yield ref.get().to_dict() or {}
        ref.update({"state": "expired"})
        return
    for _ in range(16):
        time.sleep(0.75)
        yield ref.get().to_dict()


def _phone_command(fields: dict, done_text: str) -> str:
    for d in _replies(fields):
        if d.get("state") == "done":
            return done_text
        if d.get("state") == "failed":
            return f"Couldn't: {d.get('error')}"
    return "The phone didn't respond (is it online, with Viola's notification access on?)."


def verify_fingerprint(reason: str, timeout: float = 45) -> tuple[bool, str]:
    """Ask the phone for a fingerprint (Android's own prompt, strong biometrics) instead of the security code.
    True only if this exact request was answered with a match within the timeout."""
    for d in _replies({"action": "fingerprint", "reason": reason[:90]}, timeout):
        if d.get("state") == "done":
            return (True, "Fingerprint matched.") if d.get("verified") is True else (False, "Not verified.")
        if d.get("state") == "failed":
            return False, d.get("error") or "Fingerprint check failed."
    return False, "No fingerprint within 45 seconds (is the phone nearby and online?)."


def read_call_history(unlocked: bool, who: str = "", only: str = "", limit: int = 15) -> str:
    """Recent phone calls (not WhatsApp calls), newest first, read from the phone's call log."""
    if not unlocked:
        return LOCKED
    for d in _replies({"action": "call_log", "limit": 100 if who or only else max(1, min(limit, 50))}):
        if d.get("state") == "failed":
            return f"Couldn't read call history: {d.get('error')}"
        if d.get("state") == "done":
            break
    else:
        return "The phone didn't respond (is it online, with Viola's notification access on?)."
    calls = d.get("calls") or []
    if who:
        calls = [c for c in calls if _matches_contact(c.get("name") or c.get("number") or "", [who])]
    if only:
        calls = [c for c in calls if c.get("type") == only]
    if not calls:
        return f"No {only + ' ' if only else ''}calls{' with ' + who if who else ''} in recent call history."
    lines = []
    for c in calls[:limit]:
        when = datetime.fromtimestamp(c["at"] / 1000).strftime("%d %b %I:%M %p")
        mins = f", {c['seconds'] // 60} min {c['seconds'] % 60} s" if c.get("seconds") else ""
        lines.append(f"{when} {c.get('name') or c.get('number')}: {c['type']}{mins}")
    return "\n".join(lines)


# Private apps and chats require verification for voice, chat and screen takeover.
# A fingerprint or security code allows private opens for ten minutes across the
# voice agent and the brain (kept in config/verified, so a code said on a call counts for the screen worker too).
PRIVATE = re.compile(r"whats\s?app|instagram|\binsta\b|telegram|messenger|facebook|snapchat|\bsignal app|\bsms\b|"
                     r"\bmessages?\b|\bgallery\b|google photos|gmail|\be-?mails?\b|\bmails?\b|inbox|\bchats?\b|"
                     r"\bdms?\b|wa\.me|t\.me/|\bvault\b|hidden folder|private|வாட்ஸ்|இன்ஸ்டா|மெசேஜ்", re.I)
# The app in front (phone package, laptop window title): reading it on screen is private too.
PRIVATE_APPS = re.compile(r"whatsapp|instagram|telegram|facebook\.orca|messenger|snapchat|messaging|\.mms\b|gallery|"
                          r"photos|gmail|\.email\b|outlook|inbox|signal", re.I)
VERIFY_FOR = 600


def laptop_free() -> bool:
    """With VIOLA_LAPTOP_AUTH=0 the laptop skips fingerprint and code prompts. Sending,
    deleting, buying... still get a plain yes; passwords and payments stay refused; the phone keeps its checks."""
    return os.getenv("VIOLA_LAPTOP_AUTH", "1") == "0"


_TYPING = re.compile(r"\b(?:type|typing|write|writing|insert|append|paste|dictat\w+|undo|redo|replace|correct|rewrite|edit|"
                     r"add (?:a |the |this |some )?(?:text|words?|lines?|space|it))\b|ezhuthu|டைப்", re.I)
_PERSONAL = re.compile(r"\b(?:send|tell|read|show|check|delete|forward|reply to|share|export|search|find|password|otp|code|who|history|log ?in|"
                       r"bank|pay|order|buy|tap|click|press|hit|submit)\b|anup+u|அனுப்ப|அழுத்த", re.I)
_TOUCH = re.compile(r"\b(?:tap|click|press|scroll|take ?over)\b", re.I)
NO_CHECK = ("No fingerprint is needed for that: typing and editing on the current screen are routine. Just do it with the "
            "screen tools and don't mention a fingerprint.")


def routine(what: str) -> bool:
    """Typing is routine. Presses (even a send arrow), sends and private chats still need checks."""
    what = re.sub(r'["“][^"”]*["”]', "", what or "")  # the words to be typed don't count
    return bool(_TYPING.search(what)) and not _PERSONAL.search(what)


def laptop_touch(reason: str) -> bool:
    """Check for a routine laptop press or scroll with laptop authentication disabled."""
    return laptop_free() and bool(_TOUCH.search(reason or "")) and not re.search(
        r"\b(?:send|delete|pay|buy|order|mail|whatsapp|phone)\b", reason or "", re.I)


def _verified_doc():
    return _me().collection("config").document("verified")


def mark_verified() -> None:
    """Allow private opens for ten minutes after code or fingerprint verification."""
    _verified_doc().set({"until": time.time() + VERIFY_FOR})


def verified() -> bool:
    try:
        return time.time() < float((_verified_doc().get().to_dict() or {}).get("until", 0))
    except Exception:  # noqa: BLE001
        return False


def ensure_verified(what: str) -> str:
    """Return an empty string after verification, otherwise explain why the app stays closed."""
    if verified():
        return ""
    ok, why = verify_fingerprint(what)
    if ok:
        mark_verified()
        return ""
    return (f"Not opened: {what} is private, so it needs a fingerprint or security code. {why} "
            "Ask the user to touch the fingerprint sensor (call again) or say/type the code (unlock), then retry.")


def open_phone_app(app: str) -> str:
    """Open an app on the phone, e.g. "YouTube", "WhatsApp", "Maps", "Spotify". Private apps (WhatsApp,
    Instagram, messages, gallery, mail) require a fingerprint first. Before calling, ask the user
    to touch the fingerprint sensor on the phone.

    Args:
        app: The app's name as it appears on the phone.
    """
    if PRIVATE.search(app) and (why := ensure_verified(f"Open {app}")):
        return why
    return _phone_command({"action": "open_app", "app": app}, f"Opened {app} on the phone.")


def open_on_phone(url: str) -> str:
    """Open a link on the phone (a website, a YouTube search, a Maps location). Private ones (a WhatsApp chat,
    Instagram, mail) first ask for a fingerprint.

    Args:
        url: Full https:// link, e.g. https://www.youtube.com/results?search_query=lofi
    """
    if PRIVATE.search(url) and (why := ensure_verified("Open a private link")):
        return why
    return _phone_command({"action": "open_url", "url": url}, f"Opened {url} on the phone.")


REPLY_RULES = f"""WhatsApp and SMS:
- Reading or sending WhatsApp and sending SMS require the security code. Never repeat the code.
- Use read_whatsapp for recent messages and send_whatsapp for replies to recent chats.
  For a text request use send_sms with a phone number or saved contact. If WhatsApp fails or there
  is no recent chat, offer SMS as an alternative and wait for approval.
- Match the recipient's writing style. {persona.CHAT_STYLE}
- Write briefly in the first person as the user. Do not mention the assistant unless asked to reply
  as the assistant. In that case introduce yourself as {persona.ASSISTANT} and use only the details provided.
- Read back the final message and get an explicit yes for the recipient and text before send_whatsapp or send_sms."""


def send_whatsapp(unlocked: bool, chat: str, text: str) -> str:
    """Send a WhatsApp message from the phone (replies through that chat's notification)."""
    if not unlocked:
        return LOCKED
    if any("஀" <= ch <= "௿" for ch in text):
        return "Not sent: rewrite the message in Latin letters and confirm again."
    ref = _phone().collection("wa_outbox").add({"chat": chat, "text": text, "state": "pending", "at": firestore.SERVER_TIMESTAMP})[1]
    error = "The phone didn't respond."
    for _ in range(20):  # the phone usually answers within a couple of seconds
        time.sleep(0.75)
        d = ref.get().to_dict()
        if d.get("state") == "sent":
            return f"Sent to {chat}: {text}"
        if d.get("state") == "failed":
            error = d.get("error") or error
            break
    return f"Couldn't send: {error}"


def _contacts_doc():
    return _me().collection("config").document("contact_choices")


_CONTACTS: dict | None = None  # synced phone contacts, kept current by a listener


def contacts() -> list[dict]:
    """Phone contacts as synced to the account (name, numbers, emails, nickname, relation)."""
    global _CONTACTS
    if _CONTACTS is None:
        _CONTACTS = {}

        def on_change(docs, changes, _t) -> None:
            for ch in changes:
                if ch.type.name == "REMOVED":
                    _CONTACTS.pop(ch.document.id, None)
                else:
                    _CONTACTS[ch.document.id] = {**ch.document.to_dict(), "id": ch.document.id}

        _me().collection("contacts").on_snapshot(on_change)
        time.sleep(3)  # first snapshot
    return [c for c in _CONTACTS.values() if not c.get("removed")]


def _digits(s: str) -> str:
    d = "".join(ch for ch in s if ch.isdigit())
    return d[-10:]


def find_contacts(name: str) -> list[dict]:
    """Contacts whose name (or nickname) contains this, all of them: from synced contacts, else the phone."""
    q = _norm(name)
    synced = contacts()
    if synced:
        hits = [c for c in synced if q and (q in _norm(c.get("name", "")) or q == _norm(c.get("nickname", "")))]
        return [{"name": c["name"], "number": (c.get("numbers") or [""])[0], "emails": c.get("emails", []),
                 "relation": c.get("relation", "")} for c in hits][:20]
    for d in _replies({"action": "find_contacts", "name": name}):
        if d.get("state") == "done":
            return d.get("contacts") or []
        if d.get("state") == "failed":
            raise RuntimeError(d.get("error"))
    raise RuntimeError("the phone didn't respond")


_last_ambiguous: dict[str, list[str]] = {}  # spoken name -> choices offered


def resolve_contact(said: str) -> tuple[dict | None, str]:
    """Return a unique contact or a question or error if the match is unclear."""
    if sum(ch.isdigit() for ch in said) >= 7:
        return {"name": said, "number": said}, ""
    key = _norm(said)
    try:
        matches = find_contacts(said)
    except Exception as e:
        return None, f"Couldn't look up contacts: {e}"
    if not matches and len(said.split()) > 1:
        # Search by the first word and keep close spellings.
        import difflib

        try:
            pool = find_contacts(said.split()[0])
        except Exception:
            pool = []
        scored = sorted(((difflib.SequenceMatcher(None, key, _norm(m["name"])).ratio(), m) for m in pool),
                        key=lambda x: -x[0])
        if scored and scored[0][0] >= 0.85 and (len(scored) == 1 or scored[0][0] - scored[1][0] > 0.1):
            return scored[0][1], ""
        matches = [m for r, m in scored if r >= 0.6]
    if not matches:
        return None, f"No contact called {said!r} on the phone. Ask the user for the number or the name as saved."
    # Use an earlier choice for the same words.
    chosen = (_contacts_doc().get().to_dict() or {}).get(key)
    if chosen:
        for m in matches:
            if m["name"] == chosen:
                return m, ""
    # An exact name or a single match is unambiguous.
    exact = [m for m in matches if _norm(m["name"]) == key]
    if len(matches) == 1 or (len(exact) == 1 and said.strip().lower() != said.strip().split()[0].lower()):
        return (exact or matches)[0], ""
    # Remember an exact choice from the previous list.
    for offered_key, names in list(_last_ambiguous.items()):
        if len(exact) == 1 and exact[0]["name"] in names:
            _contacts_doc().set({offered_key: exact[0]["name"]}, merge=True)
            _last_ambiguous.pop(offered_key, None)
            return exact[0], ""
    _last_ambiguous[key] = [m["name"] for m in matches]
    listing = "; ".join(f"{n}. {m['name']} (…{''.join(ch for ch in m['number'] if ch.isdigit())[-4:]})"
                        for n, m in enumerate(matches[:8], 1))
    return None, (f"AMBIGUOUS: {len(matches)} contacts match {said!r}: {listing}. Don't guess: ask the user which one "
                  "(read the names), then call again with that full name exactly. The choice is remembered.")


def describe(who: str) -> str:
    """Describe a contact by name and known relationship for calls and messages."""
    d = _digits(who)
    c = None
    for x in contacts():
        if (len(d) == 10 and any(_digits(n) == d for n in x.get("numbers", []))) or _norm(x.get("name", "")) == _norm(who):
            c = x
            break
    if not c:
        return who
    extra = ", ".join(v for v in (c.get("relation"), c.get("nickname") and f"you call them {c['nickname']}") if v)
    return f"{c['name']} ({extra})" if extra else c["name"]


def who_is(name_or_number: str) -> str:
    """Who someone is: the contact for a number or name (all matches if several), with their relation, nickname,
    emails and saved details. Use this before talking about or messaging someone.

    Args:
        name_or_number: A phone number (any format) or a name / nickname.
    """
    d = _digits(name_or_number)
    synced = contacts()
    if len(d) == 10:
        hits = [c for c in synced if any(_digits(n) == d for n in c.get("numbers", []))]
        if not hits:
            return f"{name_or_number} isn't in the contacts (unknown number). Don't guess who it is."
    else:
        q = _norm(name_or_number)
        hits = [c for c in synced if q and (q in _norm(c.get("name", "")) or q == _norm(c.get("nickname", "")))]
        if not hits:
            return f"No contact matches {name_or_number!r}." + ("" if synced else " (Contacts aren't synced yet.)")
    from tools import find_person

    lines = []
    for c in hits[:8]:
        bits = [c["name"]]
        if c.get("relation"):
            bits.append(c["relation"])
        if c.get("nickname"):
            bits.append(f"nickname: {c['nickname']}")
        bits.append("numbers " + ", ".join(c.get("numbers", [])[:2]))
        if c.get("emails"):
            bits.append("email " + ", ".join(c["emails"][:2]))
        friend = find_person(c["name"])
        if not friend.startswith("I don't know"):
            bits.append(f"as a friend: {friend}")
        lines.append(" · ".join(bits))
    head = f"{len(hits)} contacts match; ask the user which one if it matters:\n" if len(hits) > 1 else ""
    return head + "\n".join(lines)


def remember_contact(name: str, nickname: str = "", relation: str = "") -> str:
    """Remember how the user knows a contact and what to call them next time.

    Args:
        name: The contact's name as saved on the phone (from who_is).
        nickname: What the user calls them, if different.
        relation: How they know the user, e.g. "relative", "college friend", "client at Acme".
    """
    hits = [c for c in contacts() if _norm(c.get("name", "")) == _norm(name)]
    if not hits:
        return f"No contact saved exactly as {name!r}; use who_is to find the exact name."
    fields = {k: v.strip() for k, v in (("nickname", nickname), ("relation", relation)) if v.strip()}
    _me().collection("contacts").document(hits[0]["id"]).update(fields)
    if nickname:
        _contacts_doc().set({_norm(nickname): hits[0]["name"]}, merge=True)
    return f"Remembered: {hits[0]['name']}" + (f", the user calls them {nickname}" if nickname else "") + (f", {relation}" if relation else "") + "."


def send_sms(unlocked: bool, to: str, text: str) -> str:
    """Send an SMS directly from the phone to any phone number or contact name (needs security code).

    Args:
        to: The recipient's phone number or contact name as saved on the phone.
        text: The SMS message content.
    """
    if not unlocked:
        return LOCKED
    contact, question = resolve_contact(to)
    if not contact:
        return question
    for d in _replies({"action": "send_sms", "to": contact["number"], "text": text}):
        if d.get("state") == "done":
            to = f"{contact['name']} ({contact['number']})" if contact["name"] != contact["number"] else to
            return f"SMS sent to {to}: {text}"
        if d.get("state") == "failed":
            return f"Couldn't send SMS: {d.get('error')}"
    return "The phone didn't respond (is it online, with Viola running?)."
