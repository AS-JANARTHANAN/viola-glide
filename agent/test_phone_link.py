"""The phone link with a pretend phone, offline: pairing, chats, tasks, Stop, a restart of the hub, and who is kept out.

    python test_phone_link.py
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import queue
import secrets
import ssl
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlparse

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-phone-"), VIOLA_PHONE_BIND="127.0.0.1", VIOLA_PHONE_HOST="127.0.0.1",
                  VIOLA_PHONE_PORT="0", VIOLA_TAG="ViolaPhoneTest", VIOLA_SCREEN_JOBS="0")

from websockets.exceptions import ConnectionClosed  # noqa: E402
from websockets.sync.client import connect  # noqa: E402

import viola_local as v  # noqa: E402  (first: it chooses the local store)
import brains  # noqa: E402
import screen_agent  # noqa: E402
import phone_link  # noqa: E402
from sync.lan import _proof  # noqa: E402

fails = 0


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if note or not ok else ""))


def out_door(port: int):
    """A loopback port that leads through TLS to the PC, and a queue with the certificate it showed. (The test's WebSocket
    library can't do TLS from two threads; Android's can.)"""
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.check_hostname, tls.verify_mode = False, ssl.CERT_NONE
    seen, where = queue.Queue(), queue.Queue()

    async def visit(reader, writer):
        far, out = await asyncio.open_connection("127.0.0.1", port, ssl=tls)
        seen.put(out.get_extra_info("ssl_object").getpeercert(True))
        await asyncio.wait([asyncio.ensure_future(phone_link.Door._copy(reader, out)), asyncio.ensure_future(phone_link.Door._copy(far, writer))],
                           return_when=asyncio.FIRST_COMPLETED)
        out.close()
        writer.close()

    async def run():
        server = await asyncio.start_server(visit, "127.0.0.1", 0)
        where.put(server.sockets[0].getsockname()[1])
        await server.serve_forever()

    threading.Thread(target=lambda: asyncio.run(run()), daemon=True).start()
    return where.get(timeout=5), seen


class Phone:
    """What the Android app does, in Python: prove, say hello, ask, and act on the screen it pretends to have."""

    def __init__(self, link: str, control: bool = True, client: str = "", pin: str = "") -> None:
        q = {k: x[0] for k, x in parse_qs(urlparse(link).query).items()}
        self.port, self.secret, self.pin, self.control = int(q["p"]), q["s"].encode(), pin or q["c"], control
        self.client = client or secrets.token_hex(16)
        self.answers, self.events, self.did, self.refused = {}, [], [], ""
        self.screen = "Home\n1 [field] Search\n2 [button] Go"
        self.lock = threading.Lock()

    def join(self) -> bool:
        inner, seen = out_door(self.port)
        self.ws = connect(f"ws://127.0.0.1:{inner}", compression=None, max_size=4 << 20, proxy=None)
        if base64.urlsafe_b64encode(hashlib.sha256(seen.get(timeout=5)).digest()).decode().rstrip("=") != self.pin:
            self.ws.close()
            self.refused = "another PC"
            return False
        nonce = secrets.token_hex(16)
        try:
            mine = _proof(self.secret, "laptop", json.loads(self.ws.recv(timeout=5))["nonce"])
            self.ws.send(json.dumps({"t": "hello", "client": self.client, "nonce": nonce, "proof": mine}))
            welcome = json.loads(self.ws.recv(timeout=5))
        except ConnectionClosed as e:
            self.refused = str(e.rcvd.code if e.rcvd else e)
            return False
        assert welcome["proof"] == _proof(self.secret, "server", nonce) and abs(welcome["now"] - time.time()) < 5
        threading.Thread(target=self._read, daemon=True).start()
        return True

    def send(self, kind: str, msg: dict) -> str:
        msg = {"id": secrets.token_hex(16), **msg}
        with self.lock:
            self.ws.send(json.dumps({"kind": kind, "msg": msg}))
        return msg["id"]

    def ask(self, op: str, **data) -> dict:
        cid = self.send("cmd", {"device": "brain", "channel": "app", "op": op, "reply_to": self.client, **data})
        end = time.time() + 5
        while cid not in self.answers and time.time() < end:
            time.sleep(0.01)
        return self.answers.get(cid) or {"error": "no answer"}

    def hello(self) -> dict:
        return self.ask("hello", name="Test phone", control=self.control)

    def _read(self) -> None:
        try:
            for raw in self.ws:
                data = json.loads(raw)
                if "ack" in data:
                    continue
                msg = data["msg"]
                with self.lock:
                    self.ws.send(json.dumps({"ack": msg["id"]}))
                if data["kind"] == "cmd" and msg["channel"] == "app":
                    self.events.append({"kind": "LEAK"})
                elif data["kind"] == "cmd":
                    self._act(msg)
                elif msg.get("channel") == "app" and msg.get("to_client") == self.client:
                    self.answers[msg["cmd_id"]] = msg["data"]
                elif msg.get("event"):
                    self.events.append(msg["event"])
        except ConnectionClosed:
            pass

    def _act(self, c: dict) -> None:
        self.did.append(c)
        if c.get("action") == "tap":
            self.screen = "Results\n1 [text] Sunny, 31 degrees"
        state = "ended" if c.get("action") == "end" else "ready" if c.get("action") == "screen_start" else "running"
        self.send("state", {"channel": "screen", "device": "phone:screen", "cmd_id": c["id"], "session": c["session"],
                            "state": state, "ok": True, "error": None, "pkg": "org.example.app", "screen": self.screen,
                            "shot": "aGk=" if c.get("shot") else None, "captured": time.time(), "reason": c.get("text")})


def wait(what, seconds: float = 6.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if what():
            return True
        time.sleep(0.02)
    return False


def main() -> None:
    hold = threading.Event()
    hold.set()

    def step(user, shot, tough, *_rest):
        hold.wait(10)
        return {"action": "done", "summary": "It is sunny."} if "Sunny" in user else {"action": "tap", "n": 2}

    screen_agent._ask_model = step
    brains.write = lambda system, user, as_json=False: json.dumps(
        {"do": "glide", "goal": "check the weather"} if "weather" in user.rsplit("act on:", 1)[-1] else {"do": "answer", "text": "Hello from the PC."})
    v.save(VIOLA_USER_NAME="Asha")
    screen_agent.RECORD.update(said=v.HISTORY.said, did=v.HISTORY.did, live=v.HISTORY.live)
    screen_agent.start_link = lambda *a, **k: None
    brains.warm = lambda *a, **k: None
    brains.missing = lambda: []
    screen_agent.setup(None, lambda text, thread, why: None)

    phone_link.start()
    check("nothing paired: no open port", phone_link._link().hub is None and v.phone_status() == {"can": True, "paired": False, "on": False, "control": False, "name": "Your phone"})
    check("a phone task without a phone answers at once", "No phone is connected" in v.phone_task("x", "open maps"))
    import tempfile
    import urllib.error
    import urllib.request
    apk = os.path.join(tempfile.mkdtemp(), "Viola.apk")
    os.environ["VIOLA_PHONE_APP"] = apk
    check("no app in this copy: said so", "isn't part" in v.phone({"todo": "app"}).get("error", ""))
    with open(apk, "wb") as f:
        f.write(b"PK" + bytes(70000))
    with_net, phone_link._addresses = phone_link._addresses, lambda: ["127.0.0.1"]
    shop = v.phone({"todo": "app"})
    plain = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with plain.open(shop["text"], timeout=5) as r:
        check("the PC hands over the app", r.read() == b"PK" + bytes(70000) and r.headers["Content-Type"] == phone_link.Shop.KIND and set(shop["qr"]) == set("01/"))
    for other in ("/", "/viola.apk/../phone.pem", "/phone.pem"):
        try:
            code = plain.open(shop["text"].replace("/viola.apk", other), timeout=5).status
        except urllib.error.HTTPError as e:
            code = e.code
        check(f"nothing else: {other}", code == 404)
    v.phone({"todo": "app_done"})
    try:
        shut = plain.open(shop["text"], timeout=2) is None
    except OSError:
        shut = True
    check("closed with the page", shut)
    phone_link._addresses = with_net
    got = v.phone({"todo": "pair"})
    rows = got["qr"].split("/")
    check("the code is a square", len(rows) == len(rows[0]) and 40 < len(rows) < 80, f"{len(rows)}x{len(rows[0])}")
    first = Phone(got["text"])
    check("joins with the code", first.join())
    check("before hello it gets nothing", first.ask("threads").get("error") == "no answer" and not v.phone_status()["paired"])
    hi = first.hello()
    check("hello", hi.get("name") == "Asha" and "keys" not in hi, str(sorted(hi)))
    check("paired and on", v.phone_status() == {"can": True, "paired": True, "on": True, "control": True, "name": "Test phone"})
    check("the code works once", not Phone(got["text"]).join() or phone_link._link().next == "")

    said = first.ask("say", text="hello", thread="")
    check("a chat from the phone is answered", wait(lambda: any(e["kind"] == "message" and e["who"] == "viola" for e in first.events)))
    msgs = first.ask("messages", thread=said["thread"])["messages"]
    check("the History is the same one", [m["who"] for m in msgs] == ["you", "viola"] and v.messages({"thread": said["thread"]})["messages"] == msgs)

    t = time.time()
    task = first.ask("glide", goal="Check the weather")
    check("a task on the phone starts", task.get("text") == "" and wait(lambda: any(c.get("action") == "end" for c in first.did)), f"{time.time() - t:.2f}s, {[c['action'] for c in first.did]}")
    check("its result is in the History", wait(lambda: v.messages({"thread": task["thread"]})["messages"][-1]["text"] == "It is sunny."))
    first.did.clear()
    first.screen = "Home\n1 [field] Search\n2 [button] Go"
    again = first.ask("glide", goal="Check the weather again", thread=task["thread"])
    check("a second task in the same thread", again.get("thread") == task["thread"] and wait(lambda: any(c.get("action") == "end" for c in first.did)))
    first.screen = "Home\n1 [field] Search\n2 [button] Go"
    first.ask("say", text="how is the weather", thread="")
    check("a chat message typed on the phone acts on the phone", wait(lambda: sum(c.get("action") == "screen_start" for c in first.did) >= 2))
    wait(lambda: not screen_agent._now["phone"])

    first.did.clear()
    first.screen = "Home\n1 [field] Search\n2 [button] Go"
    hold.clear()
    first.ask("glide", goal="Check the weather slowly")
    wait(lambda: first.did)
    first.ask("stop")
    hold.set()
    check("Stop ends it", wait(lambda: any(c.get("action") == "end" for c in first.did)) and not any(c.get("action") == "tap" for c in first.did), str([c["action"] for c in first.did]))
    wait(lambda: not screen_agent._now["phone"])

    shown = "Grainy film, Selective, Crop, Healing, Customise, Styles, Tools, Export"
    check("Drop is Crop when Crop is on the screen", phone_link.mended("Drop this photo that looks like portrait of me.", shown) == "Crop this photo that looks like portrait of me.")
    check("the phone's own ears settle it", phone_link.mended("Prop this", shown, "crop this photo") == "Crop this")
    check("other words stay", all(phone_link.mended(x, shown + ", Clone, Edit") == x for x in ("Close this", "Open Edits", "Drag it left", "Crop it", "Make my face brighter", "", "அதை crop பண்ணு")))
    check("without the button it stays", phone_link.mended("Drop this photo", "Tools, Export") == "Drop this photo")

    # Spoken to the phone: written down here with the user's key, then judged from the screen like at the PC.
    said_now, asked, screens = [""], [], []
    listened = [v.brains.hear, v.needs_keys, screen_agent._decide]
    v.brains.hear, v.needs_keys = lambda wav, words="": (asked.append(wav[:4]), said_now[0])[1], lambda: ""
    sound = base64.b64encode(b"\1\2" * 16000).decode()

    def judge(goal, past, state):
        screens.append((goal, bool(state.get("heard")), bool(state.get("looked"))))
        if "nice" in goal:
            return {"actions": [{"action": "done", "summary": "-"}]}
        if len(past) == 0 and not state.get("looked"):
            return {"action": "look"}
        return {"action": "done", "summary": "Split."} if past else {"action": "tap", "x": 500, "y": 820, "label": "the clip"}

    screen_agent._decide = judge
    check("a cough is nothing", first.ask("heard", sound=sound) == {"said": ""} == first.ask("heard", sound="AAAA") and len(asked) == 1)
    first.did.clear()
    said_now[0] = "Split this clip here."
    out = first.ask("heard", sound=sound)
    check("a spoken command becomes a task", out.get("said") == said_now[0] and out.get("text") == "" and asked[-1] == b"RIFF", str(out))
    wait(lambda: any(c.get("action") == "end" for c in first.did))
    tap = next((c for c in first.did if c.get("action") == "tap"), {})
    check("the AI looked, then touched what has no number", any(c.get("shot") for c in first.did) and tap.get("x") == 500 and tap.get("seen") is True, str([c["action"] for c in first.did]))
    check("the AI is told that it was spoken", screens[0][1] is True)
    wait(lambda: not screen_agent._now["phone"])
    first.did.clear()
    said_now[0] = "Okay, nice."
    first.ask("heard", sound=sound)
    wait(lambda: any(c.get("action") == "end" for c in first.did))
    check("praise touches nothing", not any(c.get("action") in ("tap", "drag", "type") for c in first.did))
    wait(lambda: not screen_agent._now["phone"])
    said_now[0] = "Stop"
    check("stop with nothing running is for the app on the screen", "said" in first.ask("heard", sound=sound) and wait(lambda: screens[-1][0] == "Stop"))
    wait(lambda: not screen_agent._now["phone"])
    n = len(screens)
    said_now[0] = "And let's just see if you can type."
    check("the sound of a video is never a task", first.ask("heard", sound=sound, film=True) == {"said": said_now[0]} and not screen_agent._now["phone"] and len(screens) == n)
    said_now[0] = "Play it and stop when he says type fast."
    until = first.ask("heard", sound=sound)
    check("stop when he says: the phone gets the words", until.get("until") == "type fast" and wait(lambda: screens[-1][0] == "Play it"), str(until))
    wait(lambda: not screen_agent._now["phone"])
    said_now[0] = "Plate."
    first.ask("heard", sound=sound)
    check("a word that only sounds like the command", wait(lambda: screens[-1][0] == "Play it."), str(screens[-1]))
    wait(lambda: not screen_agent._now["phone"])
    before = "1 [text] Brightness\n2 [slider] Parameter slider for Brightness at 0\n3 [button] Apply"
    after = {"pkg": "x", "screen": before.replace("at 0", "at 25")}
    check("Apply may follow a slider without asking again", screen_agent._still_valid({"action": "tap", "n": 3}, before, "x", after)
          and screen_agent._still_valid({"action": "set", "n": 2, "to": 30}, before, "x", after)
          and not screen_agent._still_valid({"action": "set", "n": 1, "to": 30}, before, "x", {**after, "screen": "1 [text] Contrast"}))
    n = len(screens)
    said_now[0] = "Select..."
    got_ = first.ask("heard", sound=sound)
    check("half a sentence waits for its other half", got_.get("more") is True and len(screens) == n)
    said_now[0] = "Split this clip here."
    sizes = []
    v.brains.hear = lambda wav, words="": (sizes.append(len(wav)), said_now[0])[1]
    first.ask("heard", sound=sound)
    check("both halves are written down together", sizes and sizes[0] > 2 * 32000, str(sizes))
    wait(lambda: not screen_agent._now["phone"])
    # Who writes a phrase down: the phone and this PC first, a key only for what they don't agree on.
    import voice_model

    class Own:
        dead, says = False, ""
        ready = threading.Event()

        def hear(self, sound):
            return self.says
    mine, keyed, old = Own(), [], (voice_model.writer, voice_model.release)
    mine.ready.set()
    voice_model.writer, voice_model.release = (lambda: mine), (lambda: None)

    def by_key(wav, words=""):
        keyed.append(1)
        if limit[0]:
            raise v.brains.Refused("groq: 429 requests per day (RPD): Limit 100")
        return "க்ராப் பண்ணு"
    limit, v.brains.hear = [False], by_key
    who = lambda own, near, names="Crop, Tools": (setattr(mine, "says", own), phone_link._written_down(v, b"\1\2" * 9000, names, near))[1]  # noqa: E731
    check("a button's name needs nobody else", who("Drop.", "crop") == ("crop", "the phone") and who("", "open edits")[1] == "the phone")
    check("both agree: no key is used", who("Crop this photo.", "crop this photos") == ("Crop this photo.", "this PC") and not keyed)
    check("noise costs nothing", who("", "") == ("", "this PC") and not keyed)
    check("Tamil goes to the key", who("Drop on you.", "group panel") == ("க்ராப் பண்ணு", "the key") and len(keyed) == 1)
    limit[0] = True
    check("the limit is used up: what the PC heard is used", who("Crop the photo a little.", "group of water") == ("Crop the photo a little.", "this PC"))
    voice_model.writer = lambda: None
    check("without the PC's model, what the phone heard", who("", "crop this photo") == ("crop this photo", "the phone"))
    try:
        who("", "vanakkam nanba")
        check("Tamil with the limit used up is told, not guessed", False)
    except v.brains.Refused:
        check("Tamil with the limit used up is told, not guessed", True)
    voice_model.writer, voice_model.release = old
    v.needs_keys = lambda: "Add a free key first."
    check("no key: it says so", first.ask("heard", sound=sound).get("error") == "Add a free key first.")
    v.brains.hear, v.needs_keys, screen_agent._decide = listened

    off = Phone(got["text"], control=False)
    off.secret = first.secret
    off.join()
    off.hello()
    check("screen control off: said at once", "Screen control is off" in off.ask("glide", goal="open maps")["text"])
    check("one phone's requests don't reach another", not any(e["kind"] == "LEAK" for e in first.events + off.events))
    off.ws.close()
    first.hello()

    # The PC restarts: the same port, certificate and secret; the phone comes back by itself.
    link = phone_link._link()
    port = link.door.port
    link.finder.close()
    link.door.close()
    link.hub.close()
    os.environ["VIOLA_PHONE_PORT"] = str(port)
    phone_link.LINK = None
    phone_link.start()
    back = Phone(got["text"], client=first.client)
    check("after a restart it joins again", phone_link._link().door.port == port and back.join() and back.hello().get("name") == "Asha")

    wrong = Phone(got["text"])
    wrong.secret = b"x" * 32
    check("a wrong secret is kept out", not wrong.join() and wrong.refused == "1008", wrong.refused)
    check("the phone refuses another PC's certificate", not Phone(got["text"], pin="A" * 43).join())

    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(2)
        s.sendto(f"viola? {phone_link._link().print[:16]}".encode(), ("127.0.0.1", port))
        check("answers a phone that looks for it", s.recv(99).decode().split()[-1] == str(port))
    with socket.create_connection(("127.0.0.1", port)):  # connects and says nothing
        check("a silent visitor doesn't hold up the phone", "threads" in back.ask("threads"))

    new = Phone(v.phone({"todo": "pair"})["text"])
    check("a new code leaves the old phone connected", back.ask("status").get("name") == "Asha")
    new.join()
    new.hello()
    check("a new phone replaces the old one", v.phone_status()["on"] and wait(lambda: back.ask("status").get("error") if back.ws.protocol.state == 1 else True, 3) and not back.join())
    v.phone({"todo": "forget"})
    check("forgotten: it can't come back", not v.phone_status()["paired"] and not new.join())
    print(f"{fails} failed", flush=True)
    os._exit(1 if fails else 0)


if __name__ == "__main__":
    main()
