"""The direct line between the server brain (screen_agent.py) and the laptop's hands (laptop_screen.py).

Why: every step of a takeover used to travel through Firestore twice, about 0.9 s for the command and 1.3 s for the
picture coming back (measured 19 Dec 2026), and each one is a counted write on the free plan. This is a WebSocket
inside an SSH tunnel the laptop opens to the server: about 0.07 s and 0.23 s, no public port, nothing counted.

Laptop  -> ssh -L 127.0.0.1:18790 -> server 127.0.0.1:8790 (the brain listens there, on loopback only).
Both ends prove they know the same secret (challenge + HMAC) before anything else is said.
Firestore stays as the fallback: when the line is down, commands and states go the old way with the same ids, and
the laptop runs each command id once, so nothing is repeated after a reconnect.

Settings (laptop .env): VIOLA_SERVER_SSH=user@host, VIOLA_SERVER_KEY=path of the ssh key (default ~/.ssh/viola_server).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import queue
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

SERVER_PORT = 8790
LAPTOP_PORT = 18790
MAX_BYTES = 4 * 1024 * 1024
PING = 20


def _proof(who: str, nonce: str) -> str:
    secret = os.getenv("LIVEKIT_API_SECRET", "")
    if not secret:
        raise RuntimeError("no shared secret")
    return hmac.new(secret.encode(), f"viola-link:{who}:{nonce}".encode(), hashlib.sha256).hexdigest()


class Server:
    """The brain's end. One laptop at a time: a new connection replaces the old one."""

    def __init__(self) -> None:
        self._ws = None
        self._lock = threading.Lock()
        self._sinks: dict[str, Callable[[dict], None]] = {}
        self.on_hello: Callable[[dict], None] = lambda m: None
        self.on_context: Callable[[dict], None] = lambda m: None  # he moved to another window or page
        self.on_typed: Callable[[dict], None] = lambda m: None  # typed in the takeover bar's box
        self.on_answer: Callable[[dict], None] = lambda m: None  # an answer clicked in the bubble
        self._waiting: dict[str, tuple[threading.Event, dict]] = {}
        self.drops = 0

    def start(self, port: int = SERVER_PORT) -> None:
        threading.Thread(target=self._serve, args=(port,), name="viola-link", daemon=True).start()

    def _serve(self, port: int) -> None:
        import logging

        from websockets.sync.server import serve

        logging.getLogger("websockets.server").setLevel(logging.CRITICAL)  # a port check isn't an error
        while True:
            try:
                with serve(self._handle, "127.0.0.1", port, max_size=MAX_BYTES, ping_interval=PING, compression=None) as s:
                    print(f"[link] listening on 127.0.0.1:{port}", flush=True)
                    s.serve_forever()
            except Exception as e:  # noqa: BLE001
                print(f"[link] server stopped: {type(e).__name__}: {str(e)[:100]}", flush=True)
            time.sleep(5)

    def _handle(self, ws) -> None:
        try:
            mine = secrets.token_hex(16)
            ws.send(json.dumps({"nonce": mine}))
            hello = json.loads(ws.recv(timeout=10))
            if not hmac.compare_digest(str(hello.get("proof", "")), _proof("laptop", mine)):
                ws.close(1008, "no")
                return
            ws.send(json.dumps({"t": "welcome", "proof": _proof("server", str(hello.get("nonce", "")))}))
        except Exception:  # noqa: BLE001
            return
        with self._lock:
            old, self._ws = self._ws, ws
        if old is not None:
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass
        print(f"[link] laptop connected (session {hello.get('session') or 'none'})", flush=True)
        threading.Thread(target=self._call, args=(self.on_hello, hello), daemon=True).start()
        try:
            for raw in ws:
                m = json.loads(raw)
                kind = m.get("t")
                if kind == "state":
                    sink = self._sinks.get(m.get("session", ""))
                    if sink:
                        self._call(sink, m)
                elif kind == "context":
                    threading.Thread(target=self._call, args=(self.on_context, m), daemon=True).start()
                elif kind == "typed":
                    threading.Thread(target=self._call, args=(self.on_typed, m), daemon=True).start()
                elif kind == "answer":
                    threading.Thread(target=self._call, args=(self.on_answer, m), daemon=True).start()
                elif kind == "reply" and m.get("id") in self._waiting:
                    ev, box = self._waiting[m["id"]]
                    box.update(m)
                    ev.set()
        except Exception as e:  # noqa: BLE001
            print(f"[link] dropped: {type(e).__name__}", flush=True)
        finally:
            with self._lock:
                if self._ws is ws:
                    self._ws = None
                    self.drops += 1

    @staticmethod
    def _call(f, m) -> None:
        try:
            f(m)
        except Exception as e:  # noqa: BLE001
            print(f"[link] handler failed: {type(e).__name__}: {str(e)[:120]}", flush=True)

    @property
    def up(self) -> bool:
        return self._ws is not None

    def listen(self, session: str, sink: Callable[[dict], None]) -> None:
        self._sinks[session] = sink

    def unlisten(self, session: str) -> None:
        self._sinks.pop(session, None)

    def send(self, msg: dict) -> bool:
        ws = self._ws
        if ws is None:
            return False
        try:
            ws.send(json.dumps(msg))
            return True
        except Exception:  # noqa: BLE001
            return False

    def ask(self, msg: dict, timeout: float = 15.0) -> dict | None:
        """Send and wait for its reply; None when the line is down or nothing came."""
        rid, ev, box = secrets.token_hex(6), threading.Event(), {}
        self._waiting[rid] = (ev, box)
        try:
            return box if self.send({**msg, "id": rid}) and ev.wait(timeout) else None
        finally:
            self._waiting.pop(rid, None)


class _Near:
    """One end of the line inside one program: messages reach the other end in order, on its own thread."""

    def __init__(self) -> None:
        self._in: queue.Queue = queue.Queue()
        self.up, self.drops = False, 0

    def _pump(self, handle: Callable[[dict], None]) -> None:
        while True:
            m = self._in.get()
            try:
                handle(m)
            except Exception as e:  # noqa: BLE001
                print(f"[link] handler failed: {type(e).__name__}: {str(e)[:120]}", flush=True)

    def _begin(self, handle: Callable[[dict], None], name: str) -> None:
        threading.Thread(target=self._pump, args=(handle,), name=name, daemon=True).start()


class NearBrain(_Near):
    """The brain's end, with the same calls as Server."""

    listen, unlisten = Server.listen, Server.unlisten

    def __init__(self) -> None:
        super().__init__()
        self.hands: NearLaptop | None = None
        self._sinks: dict[str, Callable[[dict], None]] = {}
        self._waiting: dict[str, tuple[threading.Event, dict]] = {}
        self.on_hello = self.on_context = self.on_typed = self.on_answer = lambda m: None

    def start(self, _port: int = 0) -> None:
        if not self.up:
            self.up = True
            self._begin(self._handle, "viola-link-brain")

    def _handle(self, m: dict) -> None:
        kind = m.get("t")
        if kind == "state":
            if sink := self._sinks.get(m.get("session", "")):
                sink(m)
        elif kind == "reply" and m.get("id") in self._waiting:
            ev, box = self._waiting[m["id"]]
            box.update(m)
            ev.set()
        elif f := {"context": self.on_context, "typed": self.on_typed, "answer": self.on_answer}.get(kind):
            threading.Thread(target=Server._call, args=(f, m), daemon=True).start()  # may take long: never hold up a step

    def send(self, msg: dict) -> bool:
        if not (self.hands and self.hands.up):
            return False
        self.hands._in.put(dict(msg))
        return True

    def ask(self, msg: dict, timeout: float = 15.0) -> dict | None:
        return Server.ask(self, msg, timeout)


class NearLaptop(_Near):
    """The hands' end, with the same calls as Client."""

    def __init__(self, brain: NearBrain) -> None:
        super().__init__()
        self.brain, brain.hands = brain, self

    def start(self, handle: Callable[[dict], None]) -> "NearLaptop":
        if not self.up:
            self.up = True
            self._begin(handle, "viola-link-hands")
        return self

    def send(self, msg: dict) -> bool:
        self.brain._in.put(dict(msg))
        return True


_pair: "tuple[NearBrain, NearLaptop] | None" = None


def pair() -> "tuple[NearBrain, NearLaptop]":
    """(brain's end, hands' end) when both run in this program (VIOLA_LOCAL=1)."""
    global _pair
    if _pair is None:
        brain = NearBrain()
        _pair = brain, NearLaptop(brain)
    return _pair


class Client:
    """The laptop's end: keeps the tunnel and the socket up, reconnecting by itself (1 s, 2 s, ... 30 s)."""

    def __init__(self, on_message: Callable[[dict], None], hello: Callable[[], dict], log=print) -> None:
        self.on_message, self.hello, self.log = on_message, hello, log
        self._ws, self._ssh = None, None
        self._lock = threading.Lock()
        self.connects = 0
        self.last_up = 0.0

    @property
    def up(self) -> bool:
        return self._ws is not None

    def start(self) -> bool:
        if not os.getenv("VIOLA_SERVER_SSH") or not os.getenv("LIVEKIT_API_SECRET"):
            return False
        threading.Thread(target=self._loop, name="viola-link", daemon=True).start()
        return True

    def _tunnel(self) -> None:
        """Start ssh unless something already answers on the port (a tunnel left by a helper that was restarted)."""
        try:
            socket.create_connection(("127.0.0.1", LAPTOP_PORT), 1).close()
            return
        except OSError:
            pass
        if self._ssh and self._ssh.poll() is None:
            self._ssh.kill()
        key = os.getenv("VIOLA_SERVER_KEY") or str(Path.home() / ".ssh" / "viola_server")
        ssh = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
        self._ssh = subprocess.Popen(
            [str(ssh), "-N", "-i", key, "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=10",
             "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
             "-L", f"127.0.0.1:{LAPTOP_PORT}:127.0.0.1:{SERVER_PORT}", os.environ["VIOLA_SERVER_SSH"]],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(48):
            time.sleep(0.25)
            if self._ssh.poll() is not None:
                raise ConnectionError("ssh ended")
            try:
                socket.create_connection(("127.0.0.1", LAPTOP_PORT), 1).close()
                return
            except OSError:
                continue
        raise ConnectionError("tunnel not ready")

    def _loop(self) -> None:
        from websockets.sync.client import connect

        wait, told = 1.0, ""
        while True:
            try:
                self._tunnel()
                with connect(f"ws://127.0.0.1:{LAPTOP_PORT}", open_timeout=10, max_size=MAX_BYTES, ping_interval=PING,
                             compression=None, proxy=None) as ws:
                    nonce = secrets.token_hex(16)
                    challenge = json.loads(ws.recv(timeout=10)).get("nonce", "")
                    ws.send(json.dumps({"t": "hello", "proof": _proof("laptop", challenge), "nonce": nonce, **self.hello()}))
                    welcome = json.loads(ws.recv(timeout=10))
                    if not hmac.compare_digest(str(welcome.get("proof", "")), _proof("server", nonce)):
                        raise ConnectionError("the server didn't prove who it is")
                    self._ws, wait, told = ws, 1.0, ""
                    self.connects += 1
                    self.last_up = time.time()
                    self.log("link: connected to the server")
                    for raw in ws:
                        self.last_up = time.time()
                        try:
                            self.on_message(json.loads(raw))
                        except Exception as e:  # noqa: BLE001
                            self.log(f"link: message failed: {type(e).__name__}: {str(e)[:100]}")
            except Exception as e:  # noqa: BLE001
                why = f"{type(e).__name__}: {str(e)[:80]}"
                if why != told:  # once per reason, not every retry
                    self.log(f"link: {why}")
                    told = why
            if self._ws is not None:
                self._ws = None
                self.last_up = time.time()
                self.log("link: down, reconnecting")
            time.sleep(wait)
            wait = min(30.0, wait * 2)

    def send(self, msg: dict) -> bool:
        ws = self._ws
        if ws is None:
            return False
        with self._lock:
            try:
                ws.send(json.dumps(msg))
                return True
            except Exception:  # noqa: BLE001
                return False
