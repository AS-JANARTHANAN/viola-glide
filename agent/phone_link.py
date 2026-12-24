"""The user's Android phone, on the same Wi-Fi: pairing with a QR code, the encrypted link, and what its app may ask for.

The PC is the hub. The link is TLS with a certificate this PC makes for itself; the QR code carries its fingerprint, so the
phone talks to this PC and nobody else, and a shared secret, so this PC talks to that phone and nobody else. Nothing goes
through a server. The port is open only once a phone is being paired or is paired.

The phone app shows the chats and History kept here, and gives tasks to Glide, on the phone or on this PC. Glide on the
phone runs over the same link (sync_paths.py); the phone itself refuses payments, passwords and orders nobody approved.
"""
from __future__ import annotations

import asyncio
import base64
import datetime
import hashlib
import http.server
import ipaddress
import json
import os
import queue
import re
import secrets
import socket
import ssl
import sys
import threading
import time

import segno
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

import sync_paths
from sync.lan import PORT, Server

PAIR_FOR = 600.0  # a code on the screen works for ten minutes
ID = "phone"  # the paired phone's device id: one phone at a time


def _viola():
    """The program this runs in (viola_local.py, started as __main__)."""
    main = sys.modules.get("__main__")
    return main if hasattr(main, "HISTORY") else __import__("viola_local")


def _file(name: str):
    from pathlib import Path

    return Path(os.environ["VIOLA_DATA"]) / name


# --- This PC's certificate, addresses and the pairing code ------------------------------------------------------------

def _certificate() -> tuple[str, str]:
    """(file with key and certificate, fingerprint). Made once; a new one would unpair the phone."""
    path = _file("phone.pem")
    if not path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Viola")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=2))
                .not_valid_after(now + datetime.timedelta(days=7300))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("viola.local")]), False).sign(key, hashes.SHA256()))
        tmp = _file("phone.new")
        tmp.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
                        + cert.public_bytes(serialization.Encoding.PEM))
        os.replace(tmp, path)
    der = x509.load_pem_x509_certificate(path.read_bytes()).public_bytes(serialization.Encoding.DER)
    return str(path), base64.urlsafe_b64encode(hashlib.sha256(der).digest()).decode().rstrip("=")


def _addresses() -> list[str]:
    """This PC's private addresses, the one its internet goes over first. (Asking the way to an address sends nothing.)"""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    own = ipaddress.ip_network("100.64.0.0/10")  # Tailscale
    good = [a for a in dict.fromkeys(found) if (ip := ipaddress.ip_address(a)) in own or ip.is_private and not (ip.is_loopback or ip.is_link_local)]
    return good[:4]


class Shop:
    """Hands the phone app over on the Wi-Fi while the page that offers it is open: this one file, to whoever asks, and nothing else."""

    OPEN_FOR = 900.0
    KIND = "application/vnd.android.package-archive"

    def __init__(self) -> None:
        self.server, self.timer = None, None

    @staticmethod
    def file():
        from pathlib import Path

        return Path(os.environ.get("VIOLA_PHONE_APP") or Path(__file__).resolve().parents[1] / "Viola.apk")

    def open(self) -> dict:
        """{"qr", "text"}: the address of the app on this PC, or {"error"}."""
        where = _addresses()
        if not self.file().is_file():
            return {"error": "The phone app isn't part of this copy of Viola."}
        if not where:
            return {"error": "This PC isn't on a network. Connect it to the Wi-Fi your phone uses, then try again."}
        self.close()
        app = self.file().read_bytes()

        class Give(http.server.BaseHTTPRequestHandler):
            timeout = 20

            def do_GET(self) -> None:  # noqa: N802
                good = self.path == "/viola.apk"
                self.send_response(200 if good else 404)
                self.send_header("Content-Length", str(len(app) if good else 0))
                if good:
                    self.send_header("Content-Type", Shop.KIND)
                    self.send_header("Content-Disposition", 'attachment; filename="Viola.apk"')
                self.end_headers()
                if good and self.command == "GET":
                    self.wfile.write(app)

            do_HEAD = do_GET

            def log_message(self, *_a) -> None:
                pass

        try:
            self.server = http.server.ThreadingHTTPServer((os.getenv("VIOLA_PHONE_BIND") or "0.0.0.0", 0), Give)
        except OSError:
            return {"error": "Windows doesn't let Viola open its port for the phone."}
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_a: None  # a phone that walks away is no news
        threading.Thread(target=self.server.serve_forever, daemon=True, name="phone-app").start()
        self.timer = threading.Timer(self.OPEN_FOR, self.close)
        self.timer.daemon = True
        self.timer.start()
        return _code(f"http://{where[0]}:{self.server.server_address[1]}/viola.apk")

    def close(self) -> dict:
        server, timer, self.server, self.timer = self.server, self.timer, None, None
        if timer:
            timer.cancel()
        if server:
            server.shutdown()
            server.server_close()
        return {}


SHOP = Shop()


def _code(text: str) -> dict:
    """The text and its QR code as rows of 0 and 1."""
    code = segno.make(text, error="l", micro=False, boost_error=False)
    return {"qr": "/".join("".join("1" if x else "0" for x in row) for row in code.matrix), "text": text}


class Door:
    """The port the phone comes in through: TLS on the outside, the hub's loopback port on the inside. One thread does all of
    it: the hub's library works on a socket from two threads, and a TLS socket doesn't survive that."""

    def __init__(self, bind: str, port: int, tls: ssl.SSLContext, inside: int) -> None:
        self.tls, self.inside, self.open = tls, inside, 0
        self.loop = asyncio.new_event_loop()
        ready: queue.Queue = queue.Queue()
        threading.Thread(target=self._run, args=(bind, port, ready), daemon=True, name="phone-door").start()
        got = ready.get(timeout=10)
        if isinstance(got, Exception):
            raise got
        self.port = got

    def _run(self, bind: str, port: int, ready: queue.Queue) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            for wish in (port, 0):  # its own port again, so the phone finds it; another only when that one is taken
                try:
                    server = self.loop.run_until_complete(asyncio.start_server(self._visit, bind, wish, ssl=self.tls, ssl_handshake_timeout=10))
                    break
                except OSError:
                    if not wish:
                        raise
        except Exception as e:  # noqa: BLE001
            ready.put(e if isinstance(e, OSError) else OSError(str(e)))
            return
        self.server = server
        self.loop.set_exception_handler(lambda loop, what: None)  # a visitor that hangs up mid-handshake is no news
        ready.put(server.sockets[0].getsockname()[1])
        self.loop.run_forever()

    async def _visit(self, reader, writer) -> None:
        if self.open >= 16:
            writer.close()
            return
        self.open += 1
        inner = None
        try:
            back, inner = await asyncio.open_connection("127.0.0.1", self.inside)
            both = [asyncio.ensure_future(self._copy(reader, inner)), asyncio.ensure_future(self._copy(back, writer))]
            await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
            for t in both:
                t.cancel()
        except OSError:
            pass
        finally:
            self.open -= 1
            for w in (writer, inner):
                if w:
                    w.close()

    @staticmethod
    async def _copy(reader, writer) -> None:
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        except (OSError, asyncio.CancelledError):
            pass

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.server.close)


class Link:
    """One hub, one phone."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.hub: Server | None = None
        self.door: Door | None = None
        self.next = ""  # the secret in the code on the screen, until a phone uses it
        self.next_until = 0.0
        self.control = False  # the phone's screen control is switched on
        self.finder: socket.socket | None = None
        try:
            self.saved = json.loads(_file("phone.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.saved = {}

    # --- State

    def _save(self, **data) -> None:
        self.saved = {**self.saved, **data}
        tmp = _file("phone.tmp")
        tmp.write_text(json.dumps(self.saved), encoding="utf-8")
        os.replace(tmp, _file("phone.json"))

    def status(self) -> dict:
        hub = self.hub
        on = bool(self.saved.get("secret") and hub and hub.up(self.saved["secret"].encode()))
        return {"can": True, "paired": bool(self.saved.get("secret")), "on": on, "control": on and self.control,
                "name": self.saved.get("name") or "Your phone"}

    # --- The hub

    def open(self) -> None:
        with self.lock:
            if self.hub:
                return
            first = self.saved.get("secret") or secrets.token_hex(32)  # nothing paired: a secret nobody has
            pem, self.print = _certificate()
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
            tls.load_cert_chain(pem)
            bind = os.getenv("VIOLA_PHONE_BIND") or "0.0.0.0"
            wish = int(os.getenv("VIOLA_PHONE_PORT") or self.saved.get("port") or PORT)
            hub = Server(bind="127.0.0.1", port=0, secret=first)  # only this PC reaches it; the phone comes through the door
            try:
                self.door = Door(bind, wish, tls, hub.port)
            except OSError:
                hub.close()
                raise
            self.hub = hub
            if self.door.port != self.saved.get("port"):
                self._save(port=self.door.port)
            os.environ["VIOLA_SYNC"] = "lan"
            sync_paths.use(self.hub)
            self.hub.listen("cmd", self._asked)
            _viola().EVENTS.also = self._news
            self._answer_finders(bind)

    def _answer_finders(self, bind: str) -> None:
        """The router gave this PC another address: the phone calls out on the Wi-Fi and this answers with the port. (It proves
        nothing by itself; the certificate and the secret do.)"""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind((bind, self.door.port))
        except OSError:
            return
        self.finder = s

        def run() -> None:
            want = f"viola? {self.print[:16]}".encode()
            while True:
                try:
                    data, who = s.recvfrom(64)
                    if data == want:
                        s.sendto(f"viola! {self.print[:16]} {self.door.port}".encode(), who)
                except ConnectionResetError:
                    continue  # Windows: an earlier answer found nobody
                except OSError:
                    return

        threading.Thread(target=run, daemon=True, name="phone-finder").start()

    # --- Pairing

    def pair(self) -> dict:
        where = [os.environ["VIOLA_PHONE_HOST"]] if os.getenv("VIOLA_PHONE_HOST") else _addresses()
        if not where:
            return {"error": "This PC isn't on a network. Connect it to the Wi-Fi your phone uses, then try again."}
        with self.lock:
            self.next, self.next_until = secrets.token_urlsafe(24), time.time() + PAIR_FOR
            try:
                self.open()
            except OSError:
                self.next = ""
                return {"error": "Windows doesn't let Viola open its port for the phone."}
            self.hub.also(self.next.encode(), PAIR_FOR)
        text = f"viola://pair?h={','.join(where)}&p={self.door.port}&s={self.next}&c={self.print}&n={_url(socket.gethostname())}"
        return _code(text)

    def forget(self) -> dict:
        with self.lock:
            if self.hub and self.saved.get("secret"):
                self.hub.drop(self.saved["secret"].encode())
            self.saved.pop("secret", None)
            self.saved.pop("name", None)
            self.control = False
            self._save()
        return self.status()

    def _hello(self, cmd: dict) -> None:
        """The first message of a phone. One that came with the code on the screen becomes the paired one."""
        used = self.hub.secret_of(cmd["reply_to"])
        with self.lock:
            if self.next and used == self.next.encode() and time.time() < self.next_until:
                old = self.saved.get("secret")
                self._save(secret=self.next)
                self.next = ""
                self.hub.promote(used)
                if old:
                    self.hub.drop(old.encode())
            if not self.saved.get("secret") or used != self.saved["secret"].encode():
                raise ValueError("not paired")
            name = " ".join(str(cmd.get("name") or "").split())[:40] or "Your phone"
            if name != self.saved.get("name"):
                self._save(name=name)
            self.control = bool(cmd.get("control"))
        _viola()._me().collection("devices").document(ID).set({"kind": "phone", "name": name})
        _viola().EVENTS.add("phone")

    # --- The phone app's requests

    def _news(self, row: dict) -> None:
        """What the window hears, the phone hears too: new messages, a changed History, Glide going on or off."""
        if self.status()["on"] and row["kind"] in ("message", "threads", "glide", "status"):
            self.hub.send("state", {"channel": "app", "event": row})

    def _asked(self, cmd: dict) -> None:
        if cmd.get("channel") == "app" and cmd.get("device") == "brain" and isinstance(cmd.get("reply_to"), str):
            threading.Thread(target=self._answer, args=(cmd,), daemon=True).start()

    def _answer(self, cmd: dict) -> None:
        v = _viola()
        try:
            if cmd.get("op") == "hello":
                self._hello(cmd)
            if self.hub.secret_of(cmd["reply_to"]) != (self.saved.get("secret") or "").encode():
                return
            out = PHONE_OPS[cmd.get("op")](v, cmd)
        except Exception as e:  # noqa: BLE001
            v.log(f"phone request failed: {type(e).__name__}: {str(e)[:120]}")
            out = {"error": "That didn't work. Please try again."}
        self.hub.send("state", {"channel": "app", "to_client": cmd["reply_to"], "cmd_id": cmd["id"], "data": out})


def _url(text: str) -> str:
    from urllib.parse import quote

    return quote(text[:30], safe="")


def _summary(v, _cmd=None) -> dict:
    """Only what the phone shows: never keys, never settings."""
    s = v.status({})
    return {"name": s["name"], "pc": socket.gethostname(), "ready": not s["needs"], "laptop_live": s["live"]}


def _on_phone(v, cmd: dict, heard: bool = False) -> dict:
    """A task typed into Glide on the phone: straight to the phone's screen, no detour through the chat model."""
    goal = " ".join(str(cmd.get("goal") or "").split())[:2000]
    if not goal:
        return {"error": "Say what to do."}
    if (waits := v.screen_agent.phone_asks(goal, heard)) is not None:
        return {"thread": v.known(cmd.get("thread")) or "", "text": waits}
    thread = v.known(cmd.get("thread")) or v.HISTORY.begin(goal, "glide")
    v.HISTORY.add(thread, "sir", goal, device="phone")
    if refused := v.phone_task(thread, goal, heard):
        v.HISTORY.add(thread, "viola", refused)
    return {"thread": thread, "text": refused}


_STOP = re.compile(r"(?:please |glide |viola )*(?:stop|stop it|stop that|cancel|niruthu|nippaatu|நிறுத்து|ஸ்டாப்)(?: ?(?:pannu|pannunga|பண்ணு))?", re.I)


_MISHEARD = {"plate": "Play it.", "blade": "Play it.", "played": "Play it.", "plait": "Play it.", "slept": "Split.", "spit": "Split.", "splits": "Split.",
             "pose": "Pause.", "paws": "Pause.", "on do": "Undo.", "and do": "Undo."}  # one word said alone: what it sounds like is no command
_UNTIL = re.compile(r"\b(?:stop|pause)(?: it| the video| there| this)? (?:when|where|once|as soon as|at the point where)(?: it| he| she| they| the video| the voice| i)? (?:says?|said|tells?|hears?|speaks?) (.{2,60})", re.I)
_open: dict = {}  # the last phrase, when its sentence wasn't over: {"sound", "at"}
_CUT = re.compile(r".*(?:\.\.\.|…)|(?:please |now )*(?:select|choose|pick|open|add|move|set|make|create|change|put|go to)(?: the| a| an| my)*"
                  r"|.*\b(?:the|a|an|number|and|or|for|from|my|with|of|except|without)", re.I)


def unfinished(said: str) -> bool:
    """Did the user only take a breath? "Select...", "Choose file number"."""
    return bool(_CUT.fullmatch(said.strip(" .,!") if not re.search(r"(?:\.\.\.|…)\s*$", said) else said.strip()))


_VERBS = set("open close play stop pause add select choose pick delete remove make increase reduce decrease change split cut go move drag set turn create import export undo redo next back "
             "scroll tap click press type write show hide lower raise put take use apply cancel save find search zoom rotate give keep try start mute i a the this and no yes it my me "
             "brighten darken warm cool blur sharpen please okay now can could so what how is do let".split())


def mended(said: str, names: str, near: str = "") -> str:
    """"Drop this photo" with a Crop button on the screen: the first word becomes the button that sounds like it. near: what the
    phone's own recogniser understood. A word that is a command by itself stays as it is."""
    m = re.match(r"\W*([A-Za-z]{3,})\b", said)
    word = m[1].lower() if m else ""
    buttons = {w.strip().lower(): w.strip() for w in names.split(",") if re.fullmatch(r"\s*[A-Za-z]{3,}\s*", w)}
    if not word or word in _VERBS or any(word in b.lower().split() for b in names.split(",")):
        return said
    other = (re.findall(r"[a-z]+", near.lower()) or [""])[0]
    alike = [other] if other in buttons else [b for b in buttons if len(b) > 3 and (b[1:] == word[1:] or b[:-1] == word[:-1] or b == word + "s" or word == b + "s")]
    return said[:m.start(1)] + buttons[alike[0]] + said[m.end(1):] if len(alike) == 1 else said


_APPS = ("edits", "capcut", "inshot", "snapseed", "instagram", "chrome", "whatsapp", "youtube", "gmail", "spotify", "photos", "gallery", "camera", "settings", "viola")
_rest: dict = {}  # the timer that lets the PC's own speech model go again


def _same(a: str, b: str) -> float:
    """How alike two hearings of one phrase are, 0 to 1."""
    import difflib

    plain = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())  # noqa: E731
    return difflib.SequenceMatcher(None, plain(a), plain(b)).ratio()


def _command(near: str, names: str) -> bool:
    """Is this, word for word, a button on the screen, an everyday command, or "open" and a well-known app? Then nobody else has to listen."""
    import screen_plan

    screen = "\n".join(f"{i} [button] {n.strip()}" for i, n in enumerate(names.split(","), 1) if n.strip())
    app = screen_plan.open_named(near)
    return bool(screen_plan.on_screen(near, screen, loose=False) or app and app["app"] in _APPS)


def _written_down(v, sound: bytes, names: str, near: str) -> tuple[str, str]:
    """(the words, who wrote them down). The phone and this PC listen by themselves first: that costs nothing, and a free key allows only
    about a hundred recordings a day. The key is for what they don't agree on, Tamil above all. near: what the phone understood."""
    import hear
    import voice_model

    v.brains.heard.update(language="english", sure=0.0)
    if near and _command(near, names):
        return near, "the phone"
    own, model = "", voice_model.writer()
    if model and model.ready.is_set():
        own = voice_model.right_names(model.hear(sound), [])
        if old := _rest.pop("timer", None):
            old.cancel()
        _rest["timer"] = threading.Timer(900, lambda: None if v.screen_agent._live else voice_model.release())  # it needs most of a gigabyte
        _rest["timer"].daemon = True
        _rest["timer"].start()
        if own and near and _same(own, near) >= 0.55:
            return own, "this PC"
        if not own and not near:
            return "", "this PC"  # noise
    try:
        return " ".join(v.brains.hear(hear.as_wav(sound), v.screen_agent.phone_words(names)).split()), "the key"
    except v.brains.Refused:
        known = _VERBS | {w for n in names.lower().split(",") for w in n.split()}
        for text, who in ((own, "this PC"), (near, "the phone")):
            v.brains.heard.update(language="english", sure=0.0)
            if set(re.findall(r"[a-z]+", text.lower())) & (known - {"i", "a", "the", "it", "my", "me", "this", "so", "is", "do", "no", "yes", "how", "what"}):
                return text, who
        raise


def _heard(v, cmd: dict) -> dict:
    """A phrase spoken to Glide on the phone: written down with the user's own key, then a task like a typed one. What it means, and
    whether anything is to be done at all, the model decides from the screen."""
    import hear

    sound = base64.b64decode(str(cmd.get("sound") or ""))
    if not 6400 <= len(sound) <= 2 * hear.RATE * 25:
        return {"said": ""}
    if needs := v.needs_keys():
        return {"error": needs}
    names, near = str(cmd.get("names") or ""), str(cmd.get("near") or "")[:200]
    began = time.time() - len(sound) / 2 / hear.RATE
    if _open.get("sound") and not cmd.get("film") and began - _open["at"] < 4 and len(_open["sound"]) + len(sound) < 2 * hear.RATE * 25:
        sound = _open["sound"] + bytes(hear.RATE // 2) + sound  # "Select..." and then "the fourth clip": one sentence
    if not cmd.get("film"):
        _open.clear()
    try:
        said, how = _written_down(v, hear.louder(sound), names, near if not cmd.get("film") else "")
    except v.brains.Refused as e:
        v.log(f"[phone] nobody could write {len(sound) / 2 / hear.RATE:.1f}s down: {re.sub(r'org_[A-Za-z0-9]+', 'org', str(e))[:260]}")
        return {"error": v.plain_error(str(e))}
    v.log(f"[phone] heard {len(sound) / 2 / hear.RATE:.1f}s, {len(said.split())} word(s), by {how}, {v.brains.heard['language'] or '-'}, sure {v.brains.heard['sure']:.2f}, "
          f"written down in {time.time() - began - len(sound) / 2 / hear.RATE:.1f}s")
    if cmd.get("film"):  # the phone's own sound, on a phone that can't listen for "stop" itself: words only, never a task
        return {"said": said}
    if not re.search(r"\w", said):
        return {"said": "", "again": True, "text": "I didn't catch that. Please say it again."} if len(near.split()) > 1 else {"said": ""}
    said = mended(said, names, near)
    if unfinished(said):
        _open.update(sound=sound, at=time.time())
        return {"said": said, "more": True}
    if v.brains.heard["sure"] < -1.1:
        _open.update(sound=sound, at=time.time())
        return {"said": said, "again": True, "text": "I didn't catch that. Please say it again."}
    said = _MISHEARD.get(said.lower().strip(" .!?,"), said)
    if m := _UNTIL.search(said):  # the phone listens to the video itself and stops it there
        words = m[1].strip(" .!?,\"'")
        rest = re.sub(r"(?:\s+and)?\s*$", "", said[:m.start()]).strip(" ,.") or "play"
        return {"said": said, "until": words, **_on_phone(v, {"goal": rest, "thread": cmd.get("thread")}, heard=True)}
    if (waits := v.screen_agent.phone_asks(said, True)) is not None:
        return {"said": said, "text": waits}
    if v.screen_agent.phone_answer(said):
        return {"said": said, "text": ""}
    if _STOP.fullmatch(said.strip(" .!")) and v.screen_agent.phone_busy():  # else it means the video that plays
        return {"said": said, **_stop(v, cmd)}
    return {"said": said, **_on_phone(v, {"goal": said, "thread": cmd.get("thread")}, heard=True)}


def _stop(v, cmd: dict) -> dict:
    return {"text": v.screen_agent.stop_phone_screen()}


PHONE_OPS = {
    "hello": _summary, "status": _summary, "threads": lambda v, c: v.threads(c), "messages": lambda v, c: v.messages(c),
    "say": lambda v, c: v.say({"text": c.get("text"), "thread": c.get("thread"), "source": "phone"}),
    "answer": lambda v, c: {} if v.screen_agent.phone_pressed(str(c.get("id") or ""), c.get("yes") is True) else {"error": "That question is over. Nothing was pressed."},
    "glide": _on_phone, "heard": _heard, "stop": _stop, "remove": lambda v, c: v.remove(c),
}

LINK: Link | None = None
_making = threading.Lock()


def _link() -> Link:
    global LINK
    with _making:
        LINK = LINK or Link()
        return LINK


def start() -> None:
    """At Viola's start: listen for the phone only when one is paired."""
    link = _link()
    if link.saved.get("secret"):
        link.open()


def status() -> dict:
    return _link().status()


def handle(req: dict) -> dict:
    """The window's requests: app (offers the phone app), pair (shows the code), forget, or just how things stand."""
    todo = req.get("todo")
    if todo == "app":
        return SHOP.open()
    if todo == "app_done":
        return SHOP.close()
    return _link().pair() if todo == "pair" else _link().forget() if todo == "forget" else _link().status()
