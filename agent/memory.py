"""Viola's long-term memory: every chat, call and task, grouped into 24-hour conversations.

Firestore, under status/<topic>:
- conversations/<id>: started, last, channels, keywords (all words from its interactions, for lookup), count.
- conversations/<id>/interactions/<auto>: at, channel (chat / call_in / call_out / task / assistant),
  text (what was said), actions (tools used and their results), task_ids, keywords.

Grouping rule: a conversation starts with the first interaction after the previous one closed and takes
every interaction in the next 24 hours, whatever the channel, so a task talked about in chat, then on a call
Viola made, then in the app, sits in one record; each interaction keeps its own channel and time. The 25th
hour opens a new conversation.

Finding things later doesn't load the history: conversations are first narrowed by keyword
(array-contains-any on their keyword list), then only their matching interactions are read.
"""

import re
from file_memory import clean, words as file_words
from datetime import datetime, timedelta, timezone

from store import firestore

import persona
import tools
from wa_tools import _me

WINDOW = timedelta(hours=24)
STOP = set("""a an the and or but if of to in on at for from by with about is are was were be been am do does did
have has had i me my you your he him his she her it its we our they them this that these those what which who whom
when where why how not no yes ok okay sir viola please can could would should will shall just also there here
any some all more most very really then than so too now later today tomorrow yesterday get got go going went
tell told say said ask asked check checked want need let make made one two three nu la ah ku da ok seri sari
pannu panna panni panren pannunga enna ennachu illa iruku irukku aama as up us go oh hi ya na va""".split())

# Words too common to identify a past discussion on their own.
GENERIC = set("""mail mails email emails message messages msg call calls called file files folder task tasks check
checking checked receive received send sent reply replied discuss discussed talk talked earlier previous previously
before last regarding related about thing things work project projects whatsapp chat inbox find found search
remind reminder""".split())


def _conversations():
    return _me().collection("conversations")


def keywords(*texts: str) -> list[str]:
    """Lower-case words worth searching on (English, Tanglish and Tamil), no stop words."""
    words = []
    for t in texts:
        for term in file_words(t):
            if term.isdigit() and len(term)<=7 and term not in words:
                words.append(term)
        for w in re.findall(r"[a-z0-9][a-z0-9@_-]*[a-z0-9]|[஀-௿]{2,}", (t or "").lower()):
            # Two letters count ("HP", "AI"); short filler words are in STOP.
            if len(w) >= 2 and w not in STOP and not w.isdigit() and w not in words:
                words.append(w)
    return words


def _current(now: datetime):
    """The open 24-hour conversation, or a new one."""
    latest = _conversations().order_by("started", direction=firestore.Query.DESCENDING).limit(1).get()
    if latest:
        d = latest[0].to_dict()
        if d.get("started") and now - d["started"] < WINDOW:
            return latest[0].reference
    cid = now.astimezone(tools.IST).strftime("%Y-%m-%d_%H%M")
    ref = _conversations().document(cid)
    ref.set({"started": now, "last": now, "channels": [], "keywords": [], "count": 0}, merge=True)
    return ref


def log_interaction(channel: str, text: str, actions: list[dict] | None = None, task_ids: list[str] | None = None,
                    at: datetime | None = None, key: str | None = None) -> str:
    """Save one interaction. actions: [{"tool", "args", "result"}]. Never raises (memory must not break a call).
    key: save under this id, replacing what was saved before (a call saved while it's still going on)."""
    try:
        now = at or datetime.now(timezone.utc)
        text = clean(text,8000)
        actions = [{"tool": a.get("tool", ""), "args": clean(a.get("args", ""),300), "result": clean(a.get("result", ""),600)}
                   for a in (actions or [])][:40]
        words = keywords(text, *(f"{a['tool']} {a['args']} {a['result']}" for a in actions))[:300]
        conv = _current(now)
        row = {"at": now, "channel": channel, "text": (text or "")[:8000], "actions": actions,
               "task_ids": task_ids or [], "keywords": words}
        first = True
        if key:
            ref = conv.collection("interactions").document(key)
            old = ref.get()
            first = not old.exists
            if old.exists:
                row["at"] = old.to_dict().get("at", now)  # keeps its place in time: when the call started
            ref.set(row,merge=True)
        else:
            conv.collection("interactions").add(row)
        conv.update({
            "last": now, "count": firestore.Increment(1 if first else 0), "channels": firestore.ArrayUnion([channel]),
            "keywords": firestore.ArrayUnion(words[:200]),
        })
        return conv.id
    except Exception as e:
        print(f"memory: couldn't log {channel}: {e}", flush=True)
        return ""


def _when(dt: datetime) -> str:
    return dt.astimezone(tools.IST).strftime("%a %d %b, %I:%M %p")


CHANNEL = {"chat": "app chat", "call_in": "incoming call", "call_out": "outgoing call",
           "task": "task", "assistant": "voice assistant", "screen": "phone screen task"}


def _line(i: dict, chars: int = 400) -> str:
    acts = "; ".join(f"{a['tool']}({a['args'][:80]}) -> {a['result'][:160]}" for a in i.get("actions", []))
    text = " ".join((i.get("text") or "").split())
    files = " ".join(f.get("title","") for f in i.get("files",[]))
    if files:
        text = "Files: "+files[:150]+" | "+text
    return f"[{_when(i['at'])}, {CHANNEL.get(i['channel'], i['channel'])}] {text[:chars]}" + (f" | Actions: {acts}" if acts else "")


def recent_context(max_items: int = 10, chars: int = 2500, per_item: int = 300) -> str:
    """What happened in the current 24-hour conversation, oldest first, for Viola's instructions."""
    try:
        latest = _conversations().order_by("started", direction=firestore.Query.DESCENDING).limit(1).get()
        if not latest or datetime.now(timezone.utc) - latest[0].to_dict()["started"] > WINDOW:
            return "Nothing yet in the last 24 hours."
        docs = latest[0].reference.collection("interactions").order_by(
            "at", direction=firestore.Query.DESCENDING).limit(max_items).get()
        lines = [_line(d.to_dict(), per_item) for d in reversed(docs)]
        out = "\n".join(lines)
        return out[-chars:] if len(out) > chars else out
    except Exception as e:
        return f"(couldn't load recent context: {e})"


def recall_history(question: str, about: str, days: int = 90) -> str:
    """Look through saved conversations (chats, calls, tasks) for something discussed or done before,
    e.g. "Did we see that email?", "What did I say about the project folder?". Answer ONLY from what this
    returns; if it finds nothing, say you couldn't find it, never make it up.

    Args:
        question: The question, as the user asked it.
        about: Key words in English and as originally used, e.g. "project folder, spam".
    """
    # Only the specific words count: "any Infosys interview mail?" must not match every talk about mail.
    words = [w for w in keywords(about) if w not in GENERIC] or [w for w in keywords(question) if w not in GENERIC]
    if not words:
        return "Give me some specific key words to look for (names, companies, projects, files)."
    since = datetime.now(timezone.utc) - timedelta(days=days)
    # array-contains-any takes up to 30 values.
    convs = _conversations().where(filter=firestore.FieldFilter("keywords", "array_contains_any", words[:30])).get()
    convs = sorted((c for c in convs if c.to_dict().get("started", since) >= since),
                   key=lambda c: c.to_dict()["started"], reverse=True)[:8]
    hits = []
    for c in convs:
        for d in c.reference.collection("interactions").where(
                filter=firestore.FieldFilter("keywords", "array_contains_any", words[:30])).get():
            i = d.to_dict()
            score = len(set(words) & set(i.get("keywords", [])))
            hits.append((score, i["at"], i, c.id))
    from file_service import recall_file
    evidence = recall_file(question, about)
    if evidence.startswith("File evidence"):
        if not hits:
            return evidence
        hits.append((1000,datetime.now(timezone.utc),dict(at=datetime.now(timezone.utc),channel="chat",text=evidence[:680]),"files"))
    if not hits:
        return (f"NOTHING FOUND in saved history (searched {len(words)} key words over {days} days). Tell the user you "
                "couldn't find an earlier discussion and offer to check now.")
    hits.sort(key=lambda h: (-h[0], -h[1].timestamp()))
    best = sorted(hits[:6], key=lambda h: h[1])
    return ("FOUND in saved history (oldest first). Answer from this only, mention when it was and what was "
            "decided or done:\n" + "\n".join(f"- {_line(i, 700)}" for _, _, i, _ in best))


CALL_LINE = __import__("re").compile(r"^\[(\d\d):(\d\d):(\d\d)\] (the user|Viola): (.+)$")


def live_line(room: str, who: str, text: str, via: str = "assistant", title: str = "Assistant") -> None:
    """One line of a call or assistant session, written as it's said: the assistant window and the screen panel
    show the thread live, and it's in the chat list even if the call ends badly."""
    try:
        me = _me()
        now = datetime.now(timezone.utc)
        me.collection("messages").document(f"{room}-{int(now.timestamp() * 1000)}").set({
            "from": who, "thread": room, "text": text, "at": now, "handled": True, "state": "done", "via": via})
        chat = me.collection("chats").document(room)
        fields = {"kind": "assistant" if via == "assistant" else "call", "updated": now, "last": text[:120]}
        old = chat.get()
        if not old.exists:
            fields.update(created=now, title=title)
        if via == "assistant" and who == "sir" and (old.to_dict() or {}).get("title", "Assistant") == "Assistant":
            fields["title"] = " ".join(text.split()[:7])[:48] or "Assistant"
        chat.set(fields, merge=True)
    except Exception as e:
        print(f"memory: couldn't write the assistant line: {e}", flush=True)


def save_call_chat(room: str, kind: str, reason: str, transcript: str, started: datetime, live: bool = False) -> None:
    """A call as a chat thread (chats/<room>, kind "call") with one message per line said. Assistant sessions
    are already written line by line (live_line), and so are calls since 11 Dec: live=True skips them."""
    if kind == "assistant" or live:
        return
    try:
        me = _me()
        lines = []
        for raw in transcript.splitlines():
            m = CALL_LINE.match(raw.strip())
            if m:
                h, mi, se, who, text = m.groups()
                at = started.astimezone(tools.IST).replace(hour=int(h), minute=int(mi), second=int(se), microsecond=0)
                lines.append((at, "sir" if who == "the user" else "viola", text.strip()))
        if not lines:
            return
        title = {"incoming": f"You called {persona.ASSISTANT}", "assistant": "Assistant"}.get(kind) or (
            f"{persona.ASSISTANT} called: " + " ".join(reason.split()[:6]).rstrip(".,:"))
        for n, (at, who, text) in enumerate(lines):
            me.collection("messages").document(f"{room}-{n:04d}").set({
                "from": who, "thread": room, "text": text, "at": at, "handled": True, "state": "done", "via": kind})
        me.collection("chats").document(room).set({
            "title": title, "kind": "assistant" if kind == "assistant" else "call", "created": lines[0][0],
            "updated": lines[-1][0], "last": lines[-1][2][:120]}, merge=True)
    except Exception as e:
        print(f"memory: couldn't save the call chat: {e}", flush=True)


def conversation_list(limit: int = 10) -> list[dict]:
    docs = _conversations().order_by("started", direction=firestore.Query.DESCENDING).limit(limit).get()
    return [{"id": d.id, **d.to_dict()} for d in docs]
