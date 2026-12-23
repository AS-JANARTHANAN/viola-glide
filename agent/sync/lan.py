"""A PC hub and reconnecting devices on a private WebSocket link."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import time
from copy import deepcopy
from queue import Queue

from websockets.exceptions import ConnectionClosed, InvalidHandshake
from websockets.sync.client import connect
from websockets.sync.server import serve

from .base import Sync, check_message

PORT = 8791
LOOPBACK = "127.0.0.1"
MAX_BYTES = 4 * 1024 * 1024
PEER_TTL = 300
OPTIONS = dict(compression=None, max_size=MAX_BYTES, ping_interval=20, close_timeout=2)


def _proof(secret: bytes, who: str, nonce: str) -> str:
    """Use screen_link's role-specific proof so neither end can echo the other."""
    if not isinstance(nonce, str) or len(nonce) != 32:
        raise ValueError("Invalid challenge")
    return hmac.digest(secret, f"viola-link:{who}:{nonce}".encode(), "sha256").hex()


def _read(ws) -> dict:
    data = json.loads(ws.recv(timeout=5))
    if not isinstance(data, dict):
        raise ValueError("Expected a handshake object")
    return data


def _frame(kind: str, msg: dict) -> str:
    raw = json.dumps({"kind": kind, "msg": msg}, separators=(",", ":"), allow_nan=False)
    if len(raw) > MAX_BYTES:
        raise ValueError("Sync frame too large")
    return raw


class _Outbox:
    """Keep unacknowledged frames across sockets. The owner's lock guards all changes."""

    def __init__(self, *, temporary: bool = False) -> None:
        self.temporary = temporary
        self.pending: dict[str, str] = {}
        self.ws = None
        self.queue: Queue | None = None
        self.down_since = 0.0
        self.session = object()
        self.secret = b""  # what this peer proved to know

    def expired(self) -> bool:
        """Keep the same session and outbox only through short outages."""
        return bool(self.temporary and self.down_since and time.monotonic() - self.down_since >= PEER_TTL)

    def put(self, ident: str, raw: str) -> None:
        self.pending[ident] = raw
        if self.queue is not None:
            self.queue.put(raw)

    def attach(self, ws) -> Queue:
        self.ws = ws
        self.down_since = 0.0
        self.queue = Queue()
        for raw in self.pending.values():
            self.queue.put(raw)
        return self.queue

    def detach(self, ws) -> None:
        if self.ws is ws:
            self.ws = self.queue = None
            self.down_since = time.monotonic()


def _write(ws, outgoing: Queue) -> None:
    """Keep slow socket writes off the reader and application threads."""
    try:
        while (raw := outgoing.get()) is not None:
            ws.send(raw)
    except (ConnectionClosed, OSError):
        ws.close()


class _Lan(Sync):
    def __init__(self, secret: str | None = None) -> None:
        super().__init__()
        secret = secret or os.getenv("VIOLA_SYNC_SECRET") or os.getenv("LIVEKIT_API_SECRET")
        if not secret:
            raise RuntimeError("Set VIOLA_SYNC_SECRET before starting LAN sync")
        self._secret = secret.encode()
        self._states: dict[str, dict] = {}
        self._peers: dict[str, _Outbox] = {}

    def get_state(self, device: str) -> dict | None:
        with self._lock:
            return deepcopy(self._states.get(device))

    def _publish(self, kind: str, msg: dict) -> None:
        self._route(kind, msg, None)

    def _route(self, kind: str, msg: dict, source: _Outbox | None) -> None:
        """Forward once to the other peers and deliver incoming events locally."""
        check_message(kind, msg)
        raw = _frame(kind, msg)
        with self._lock:
            if not self._claim(msg["id"]):
                return
            if kind == "state" and "device" in msg and "to_client" not in msg:
                self._states[msg["device"]] = msg
            for name, peer in list(self._peers.items()):
                if peer is source or kind == "cmd" and msg.get("channel") == "app":  # an app asks the brain, nobody else
                    continue
                # Retire abandoned devices instead of saving pictures indefinitely.
                if peer.expired():
                    del self._peers[name]
                elif self.client_id is not None or "to_client" not in msg or msg["to_client"] == name:
                    # A client sends through its hub. Only the hub selects recipients.
                    peer.put(msg["id"], raw)
            if source is not None and source.temporary and kind == "cmd" and msg.get("channel") in ("store", "app"):
                # The hub must not act on a request borrowing another peer's address.
                address = msg.get("reply_to")
                if not isinstance(address, str) or self._peers.get(address) is not source:
                    return
        if source is not None:
            self._notify(kind, msg)

    def _exchange(self, ws, peer: _Outbox, outgoing: Queue) -> None:
        """Acknowledge after receipt, including retries whose id was already seen."""
        writer = threading.Thread(target=_write, args=(ws, outgoing), daemon=True)
        writer.start()
        try:
            for raw in ws:
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError("Expected a sync frame")
                if "ack" in data:
                    with self._lock:
                        peer.pending.pop(data["ack"], None)
                    continue
                msg = data["msg"]
                self._route(data["kind"], msg, peer)
                ws.send(json.dumps({"ack": msg["id"]}))
        finally:
            outgoing.put(None)

    def close(self) -> None:
        super().close()
        with self._lock:
            sockets = [peer.ws for peer in self._peers.values() if peer.ws is not None]
            self._peers.clear()
        for ws in sockets:
            ws.close()


class Server(_Lan):
    """Run the brain's hub and expose the actual port when binding port zero."""

    def __init__(self, *, bind: str | None = None, port: int = PORT, secret: str | None = None) -> None:
        super().__init__(secret)
        self._extra: dict[bytes, float] = {}  # further secrets and how long each is good (a phone being paired)
        self.bind = bind or os.getenv("VIOLA_SYNC_BIND") or LOOPBACK
        self._server = serve(self._handle, self.bind, port, **OPTIONS)
        self.port = self._server.socket.getsockname()[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def also(self, secret: bytes, seconds: float) -> None:
        """Accept a second secret for a while: the one in a pairing code."""
        with self._lock:
            self._extra = {secret: time.monotonic() + seconds}

    def promote(self, secret: bytes) -> None:
        """From now on this is the secret."""
        with self._lock:
            self._secret = secret
            self._extra.pop(secret, None)

    def drop(self, secret: bytes) -> None:
        """Forget a device: its secret stops working and its connection ends."""
        with self._lock:
            if self._secret == secret:
                self._secret = secrets.token_bytes(32)
            gone = [n for n, p in self._peers.items() if p.secret == secret]
            sockets = [ws for n in gone if (ws := self._peers.pop(n).ws) is not None]
        for ws in sockets:
            ws.close()

    def up(self, secret: bytes) -> bool:
        """A device with this secret is connected now."""
        with self._lock:
            return any(p.ws is not None and p.secret == secret for p in self._peers.values())

    def secret_of(self, client_id: str) -> bytes:
        with self._lock:
            peer = self._peers.get(client_id)
            return peer.secret if peer else b""

    def _known(self, proof: str, nonce: str) -> bytes | None:
        """The secret this device proved to know, if any."""
        with self._lock:
            good = [self._secret, *(s for s, until in self._extra.items() if time.monotonic() < until)]
        return next((s for s in good if hmac.compare_digest(proof, _proof(s, "laptop", nonce))), None)

    def peer_session(self, client_id: str) -> object | None:
        """Let subscriptions follow the lifetime of the addressed outbox."""
        with self._lock:
            peer = self._peers.get(client_id)
            if peer and peer.expired():
                del self._peers[client_id]
                return None
            return peer.session if peer else None

    def _handle(self, ws) -> None:
        try:
            nonce = secrets.token_hex(16)
            ws.send(json.dumps({"nonce": nonce}))
            hello = _read(ws)
            secret = self._known(hello["proof"], nonce)
            if secret is None:
                ws.close(1008, "Authentication failed")
                return
            proof = _proof(secret, "server", hello["nonce"])
            name = hello["client"]
            if not isinstance(name, str) or not name:
                raise ValueError("Missing client id")
            with self._lock:
                if self._closed:
                    return
                if name not in self._peers or self._peers[name].expired() or self._peers[name].secret != secret:
                    peer = self._peers[name] = _Outbox(temporary=True)
                    peer.secret = secret
                    for state in self._states.values():
                        peer.put(state["id"], _frame("state", state))
                peer = self._peers[name]
                old = peer.ws
                outgoing = peer.attach(ws)
            try:
                if old is not None:
                    old.close()
                ws.send(json.dumps({"t": "welcome", "proof": proof, "now": time.time()}))  # commands expire by this clock
                self._exchange(ws, peer, outgoing)
            finally:
                with self._lock:
                    peer.detach(ws)
        except (ConnectionClosed, OSError):
            return
        except (ValueError, TypeError, KeyError):
            ws.close(1008, "Invalid sync message")

    def close(self) -> None:
        if self._closed:
            return
        self._server.shutdown()
        super().close()
        self._thread.join(timeout=3)


class Client(_Lan):
    """Connect in the background so callers can queue work before the hub is up."""

    def __init__(self, host: str = LOOPBACK, *, port: int = PORT) -> None:
        super().__init__()
        self._url = f"ws://{host}:{port}"
        self._name = secrets.token_hex(16)
        self._hub = self._peers["hub"] = _Outbox()
        self.connected = threading.Event()
        self.rejected = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @property
    def client_id(self) -> str:
        """Return the same reply address across reconnects."""
        return self._name

    def _authenticate(self, ws) -> None:
        challenge = _read(ws)["nonce"]
        nonce = secrets.token_hex(16)
        ws.send(json.dumps({"t": "hello", "client": self._name, "nonce": nonce,
                            "proof": _proof(self._secret, "laptop", challenge)}))
        welcome = _read(ws)
        proof = welcome.get("proof")
        if not isinstance(proof, str) or not hmac.compare_digest(proof, _proof(self._secret, "server", nonce)):
            self.rejected.set()
            raise ValueError("Authentication failed")

    def _loop(self) -> None:
        delay = 0.25
        while not self._stop.is_set():
            try:
                with connect(self._url, open_timeout=5, proxy=None, **OPTIONS) as ws:
                    self._authenticate(ws)
                    with self._lock:
                        if self._stop.is_set():
                            return
                        outgoing = self._hub.attach(ws)
                    delay = 0.25
                    self.connected.set()
                    try:
                        self._exchange(ws, self._hub, outgoing)
                    finally:
                        with self._lock:
                            self._hub.detach(ws)
            except ConnectionClosed as exc:
                if exc.rcvd and exc.rcvd.code == 1008:
                    self.rejected.set()
            except (InvalidHandshake, OSError, ValueError, TypeError, KeyError):
                pass
            finally:
                self.connected.clear()
            if self.rejected.is_set() or self._stop.wait(delay):
                return
            delay = min(30, delay * 2)

    def close(self) -> None:
        self._stop.set()
        super().close()
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout=3)
