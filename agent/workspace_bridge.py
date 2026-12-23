"""One-shot native client for Viola's existing chat and file service. No planner or separate account."""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from file_memory import Index, clean, limit, words


def backend():
    from dotenv import load_dotenv
    os.chdir(HERE)
    load_dotenv(HERE/".env")
    from wa_tools import _me
    from store import firestore
    return _me(), firestore


def key(value):
    if not isinstance(value,str) or not re.fullmatch("[0-9a-f]{64}",value):
        raise ValueError("Invalid file reference.")
    return value


def summary(card):
    sha=key(card.get("sha256"))
    result={"sha256":sha,"from":"desktop"}
    for name,n in (("name",120),("title",150),("what_it_shows",400),("text_in_it",11000),
                   ("what_we_did",360),("result",580),("kind",24),("at",40)):
        result[name]=limit(clean(card.get(name),n),n)
    if not result["title"] or len(result["at"])<10:
        raise ValueError("Missing file details.")
    result["keywords"]=[w for w in words(" ".join([result["kind"],result["title"],result["text_in_it"]])) if len(w.encode())<=45][:28]
    result["size"]=max(0,int(card.get("size",0)))
    return result


def ask(me,fs,req,wait=45):
    text=req.get("text","").strip()
    if not 0<len(text)<=6000:
        raise ValueError("Enter a message for Viola.")
    # Reuse only when the server links responses to requests. Legacy servers need isolated threads.
    previous=req.get("thread")
    if previous and not re.fullmatch(r"desktop_[a-f0-9]{32}",previous):
        raise ValueError("Invalid chat")
    thread=previous or "desktop_"+uuid.uuid4().hex
    messages=me.collection("messages")
    user=messages.document()
    chat=me.collection("chats").document(thread)
    done=threading.Event()
    answers=[]
    def changed(docs,changes,at):
        for snap in docs or ():
            row=snap.to_dict() or {}
            if row.get("from")!="viola" or row.get("state")!="done" or row.get("kind")=="update":
                continue
            if row.get("thread")!=thread or (row.get("reply_to")!=user.id and (previous or row.get("reply_to"))):
                continue
            if row.get("text") and not done.is_set():
                answers.append({"answer":str(row["text"])[:7000],"thread":thread if row.get("reply_to") else None})
                done.set()
    watch=messages.where(filter=fs.FieldFilter("thread","==",thread)).on_snapshot(changed)
    try:
        if previous:
            chat.update({"updated":fs.SERVER_TIMESTAMP})
        else:
            chat.set({"created":fs.SERVER_TIMESTAMP,"updated":fs.SERVER_TIMESTAMP,"title":clean(text,64) or "Desktop chat"})
        user.create({"from":"sir","thread":thread,"text":text,"handled":False,"at":fs.SERVER_TIMESTAMP,"source":"desktop"})
        if done.wait(wait):
            return answers[0]
        return {"pending":True,"thread":thread,"status":"Sent. Open Chat & calls to follow the reply. The server may still be working."}
    finally:
        watch.unsubscribe()


def chat(me,fs,req,out,wait=300):
    """The desktop window's chat: sends one message and streams Viola's reply as JSON lines while it fills in
    (status, steps), ending with {"answer"...}. The server brain answers it like any other chat message."""
    text=req.get("text","").strip()
    if not 0<len(text)<=6000:
        raise ValueError("Enter a message for Viola.")
    previous=req.get("thread")
    if previous and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",previous):
        raise ValueError("Invalid chat")
    thread=previous or "desktop_"+uuid.uuid4().hex
    messages=me.collection("messages")
    user=messages.document()
    chat_doc=me.collection("chats").document(thread)
    if previous and not chat_doc.get(timeout=12).exists:  # continue any device's chat, never invent one
        raise ValueError("That chat no longer exists.")
    done=threading.Event()
    lock=threading.Lock()
    last=[None]
    def emit(payload):
        with lock:
            line=json.dumps(payload,ensure_ascii=True)
            if line!=last[0]:
                last[0]=line
                out.write(line+"\n")
                out.flush()
    def changed(docs,changes,at):
        for snap in docs or ():
            row=snap.to_dict() or {}
            if row.get("from")!="viola" or row.get("reply_to")!=user.id or row.get("kind")=="update":
                continue
            steps=[{"label":clean(s.get("label"),160),"status":str(s.get("status",""))[:12]}
                   for s in (row.get("steps") or [])[-12:] if isinstance(s,dict)]
            if row.get("state")=="done":
                emit({"answer":str(row.get("text") or "")[:7000],"steps":steps,"thread":thread})
                done.set()
            elif not done.is_set():
                emit({"status":clean(row.get("status_line"),120) or "Thinking","steps":steps,"thread":thread})
    # only her reply to this message, not the whole chat again each time (every document read counts)
    watch=messages.where(filter=fs.FieldFilter("reply_to","==",user.id)).on_snapshot(changed)
    try:
        if previous:
            chat_doc.update({"updated":fs.SERVER_TIMESTAMP})
        else:
            chat_doc.set({"created":fs.SERVER_TIMESTAMP,"updated":fs.SERVER_TIMESTAMP,"title":clean(text,64) or "Desktop chat"})
        user.create({"from":"sir","thread":thread,"text":text,"handled":False,"at":fs.SERVER_TIMESTAMP,"source":"desktop"})
        emit({"status":"Sent","steps":[],"thread":thread})
        if done.wait(wait):
            return None
        return {"pending":True,"thread":thread,"status":"Still working. The reply will appear in Chat & calls."}
    finally:
        watch.unsubscribe()


def call(me,fs,req,timeout=20):
    """Ask Viola for a call from the desktop window, exactly like the app's Call button: the brain answers the
    request with a LiveKit room and token. takeover=True starts it straight on this laptop's screen."""
    ref=me.collection("calls").document()
    ref.set({"state":"requested","from":"laptop",**({"takeover":"laptop"} if req.get("takeover") else {}),
             "at":fs.SERVER_TIMESTAMP})
    try:
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            row=ref.get(timeout=6).to_dict() or {}
            if row.get("state")=="ready" and row.get("url") and row.get("token"):
                return {"url":row["url"],"token":row["token"],"room":row.get("room","")}
            time.sleep(0.6)
        return {"error":"Viola isn't answering right now. Try again in a minute."}
    finally:
        ref.update({"state":"used"})


def tasks(me,fs,thread):
    """The background tasks a chat started (taskboard.py), in plan order, for the window's live TASKS panel."""
    if not isinstance(thread,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",thread):
        raise ValueError("Invalid chat")
    rows=[]
    for doc in me.collection("tasks").where(filter=fs.FieldFilter("thread","==",thread)).get(timeout=12):
        t=doc.to_dict() or {}
        steps=t.get("steps") or []
        last=steps[-1] if steps else {}
        now=str(t.get("question") or t.get("note") or (last.get("text") if isinstance(last,dict) else last) or "")
        call=re.match(r"\s*([a-z_]+)\(",now)
        if call:  # a raw tool call ("web_search(query=...)"): just its name, in words
            now=call.group(1).replace("_"," ").capitalize()
        rows.append({"title":clean(t.get("title"),120) or "Task","status":str(t.get("status") or "queued")[:16],
                     "note":clean(now,160),"order":int(t.get("order") or 0),"device":str(t.get("device") or "")[:10]})
    rows.sort(key=lambda r:r["order"])
    return {"tasks":rows[-12:]}


def threads(me,fs,limit_=40):
    """Recent chats from every device (phone, laptop, calls), newest first, for the window's sidebar."""
    items=[]
    for doc in me.collection("chats").order_by("updated",direction=fs.Query.DESCENDING).limit(limit_).get(timeout=12):
        row=doc.to_dict() or {}
        items.append({"id":doc.id,"title":clean(row.get("title"),80) or "Chat","kind":str(row.get("kind") or "")[:16],
                      "updated":str(row.get("updated") or "")[:19]})
    return {"threads":items}


def history(me,fs,thread):
    """One chat's messages, oldest first, with Viola's steps."""
    if not isinstance(thread,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",thread):
        raise ValueError("Invalid chat")
    rows=[]
    for doc in me.collection("messages").where(filter=fs.FieldFilter("thread","==",thread)).get(timeout=15):
        m=doc.to_dict() or {}
        if m.get("from")=="viola" and m.get("state") not in (None,"done"):
            continue
        at=m.get("at")
        steps=[{"label":clean(s.get("label"),160),"status":str(s.get("status",""))[:12]}
               for s in (m.get("steps") or [])[-12:] if isinstance(s,dict)]
        text=str(m.get("text") or "")[:7000]
        if not text and m.get("media"):
            text="[attachment]"
        rows.append({"from":"viola" if m.get("from")=="viola" else "you","text":text,"steps":steps,
                     "at":at.isoformat() if hasattr(at,"isoformat") else ""})
    rows.sort(key=lambda r:r["at"])
    return {"messages":rows[-80:],"thread":thread}


def shared(me,fs,query):
    keys=words(query)[:20]
    col=me.collection("file_cards")
    if keys:
        col=col.where(filter=fs.FieldFilter("card.keywords","array_contains_any",keys))
    else:
        col=col.order_by("updated",direction=fs.Query.DESCENDING)
    items=[]
    for doc in col.limit(20).get(timeout=12):
        row=doc.to_dict() or {}
        if not row.get("card"):
            continue
        try:
            card=summary(row["card"])
        except (TypeError,ValueError,AttributeError):
            continue
        if doc.id==card["sha256"]:
            items.append(dict(card,shared=True,pinned=bool(row.get("pinned"))))
    items.sort(key=lambda c:(c["pinned"],c["at"]),reverse=True)
    return {"items":items}


def update(me,fs,req,timeout=22):
    op=req["op"]
    sha=key(req.get("sha"))
    payload={"sha":sha,"state":"new","operation":op,"at":fs.SERVER_TIMESTAMP}
    if op=="publish":
        root=Path(os.getenv("VIOLA_LOCAL_MEMORY_DIR") or Path(os.environ["LOCALAPPDATA"])/"Viola"/"Memory")
        with Index(root/"files.sqlite3") as idx:
            card=idx.card(sha)
        if not card:
            raise ValueError("Local card no longer exists.")
        payload["card"]=summary(card)
    elif op not in ("keep","unpin","forget"):
        raise ValueError("Unsupported request.")
    ref=me.collection("memory_requests").document()
    ref.create(payload)
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        state=(ref.get(timeout=6).to_dict() or {}).get("state")
        if state=="done":
            return {"status":"Shared file memory updated."}
        if state in ("failed","expired"):
            return {"error":"Viola could not confirm this file update."}
        time.sleep(1.5)
    return {"pending":True,"status":"Pending. Check that your server has the memory update."}


def main():
    req=json.loads(sys.stdin.buffer.read(65536).decode("utf-8-sig"))
    if req.get("op")=="selftest":
        return {"status":"Bridge ready"}
    me,fs=backend()
    if req["op"]=="call":
        return call(me,fs,req)
    if req["op"]=="tasks":
        return tasks(me,fs,req.get("thread"))
    if req["op"]=="threads":
        return threads(me,fs)
    if req["op"]=="history":
        return history(me,fs,req.get("thread"))
    if req["op"]=="ask":
        return ask(me,fs,req)
    if req["op"]=="shared":
        return shared(me,fs,req.get("query",""))
    return update(me,fs,req)


if __name__=="__main__" and "--chat" in sys.argv:
    real=sys.stdout
    try:
        req=json.loads(sys.stdin.buffer.read(65536).decode("utf-8-sig"))
        with contextlib.redirect_stdout(sys.stderr):
            me,fs=backend()
            final=chat(me,fs,req,real)
    except ValueError as exc:
        final={"error":str(exc)}
    except Exception:
        final={"error":"Connection unavailable. Check Chat & calls before resending."}
    if final:
        real.write(json.dumps(final,ensure_ascii=True)+"\n")
        real.flush()
elif __name__=="__main__":
    try:
        with contextlib.redirect_stdout(sys.stderr):
            response=main()
    except Exception:
        response={"error":"Connection unavailable. Check Chat & calls before retrying a request."}
    print(json.dumps(response,ensure_ascii=True))
