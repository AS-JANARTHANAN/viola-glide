"""Address device commands and screen sessions over one opt-in sync endpoint."""

from __future__ import annotations

import atexit
import logging
import os
import queue
import threading
import time
import uuid
from collections.abc import Callable

if __package__:
    from .sync import Sync, open_sync
else:  # launched from agent/
    from sync import Sync, open_sync


def enabled() -> bool:
    """Keep legacy links unless the process explicitly selects a transport."""
    return os.getenv("VIOLA_SYNC", "").strip().lower() in ("lan", "firestore")


def local() -> bool:
    """The brain and this PC's hands run in one program (the installed Viola app)."""
    return os.getenv("VIOLA_LOCAL") == "1"


def for_laptop() -> bool:
    """The laptop's screen goes over sync too. Never in the installed app: there, sync is for the phone only."""
    return enabled() and not local()


_lock = threading.Lock()
_endpoint: Sync | None = None


def endpoint(*, hub: bool = False) -> Sync:
    """Reuse the brain's startup hub or connect from a separate process."""
    global _endpoint
    with _lock:
        if not enabled():
            raise RuntimeError("Sync paths are disabled")
        if _endpoint is None:
            host = None
            if not hub and os.environ["VIOLA_SYNC"].strip().lower() == "lan":
                host = os.getenv("VIOLA_SYNC_HOST")
                if not host:
                    raise RuntimeError("Set VIOLA_SYNC_HOST for the sync client")
            _endpoint = open_sync(host=host)
            atexit.register(_endpoint.close)
        return _endpoint


def use(sync: Sync) -> None:
    """The installed app opens its own hub, with its own certificate, when a phone is paired (phone_link.py)."""
    global _endpoint
    with _lock:
        _endpoint = sync
        atexit.register(sync.close)


def _command(device: str, channel: str, fields: dict, timeout: float) -> dict:
    """Stamp JSON times and a stable id before installing the reply listener."""
    now = time.time()
    return {**fields, "id": fields.get("id") or uuid.uuid4().hex, "device": device,
            "channel": channel, "at": now, "expires": now + timeout}


def _matches(msg: dict, device: str, channel: str) -> bool:
    return msg.get("device") == f"{device}:{channel}" and msg.get("channel") == channel


def end_unknown(fields: dict, timeout: float) -> None:
    """Release a laptop takeover that a restarted brain cannot recover."""
    endpoint().send("cmd", _command("laptop", "screen", fields, timeout))


def _wait(sync: Sync, cmd: dict, timeout: float, accept: Callable[[dict], bool]) -> dict | None:
    """Wait only for this request, including when two callers use the same phone."""
    answers = queue.Queue()
    deadline = time.monotonic() + timeout

    def receive(msg: dict) -> None:
        if (msg.get("cmd_id") == cmd["id"] and _matches(msg, cmd["device"], cmd["channel"])
                and time.monotonic() <= deadline and accept(msg)):
            answers.put(msg)

    stop = sync.listen("state", receive)
    try:
        sync.send("cmd", cmd)
        return answers.get(timeout=max(0, deadline - time.monotonic()))
    except queue.Empty:
        return None
    finally:
        stop()


class Device:
    """Address the phone chosen by the existing device selector."""

    def __init__(self, sync: Sync, device: str) -> None:
        self.sync, self.device = sync, device

    def request(self, fields: dict, timeout: float = 12) -> dict | None:
        cmd = _command(self.device, "device", {**fields, "state": "pending"}, timeout)
        return _wait(self.sync, cmd, timeout, lambda m: m.get("state") in ("done", "failed"))


class Screen:
    """Bind replies, late pictures and user activity to one live screen."""

    def __init__(self, sync: Sync, device: str, session: str, receive: Callable[[dict], None]) -> None:
        self.sync, self.device, self.session = sync, device, session
        self.receive = receive
        self.sent: dict[str, int] = {}
        self.frame_number = 0
        self.start_device = self.start_id = ""
        self.captured = 0.0
        self.activity: dict = {}
        self.ended = False
        self.stop = sync.listen("state", self._state)

    def _state(self, msg: dict) -> None:
        cid = msg.get("cmd_id")
        if self.ended or not isinstance(cid, str) or cid not in self.sent:
            return
        if cid == self.start_id and _matches(msg, self.start_device, "device"):
            if msg.get("state") == "failed" and msg.get("session", self.session) == self.session:
                self.receive(msg)
            return
        if not _matches(msg, self.device, "screen") or msg.get("session") != self.session:
            return
        if msg.get("state") == "ended":
            self.ended = True
        elif not msg.get("partial"):
            # Some phones do not timestamp pictures. An older step still cannot replace a newer one.
            if self.sent[cid] < self.frame_number:
                return
            captured = msg.get("captured")
            if captured is not None:
                if not isinstance(captured, (int, float)) or captured < self.captured:
                    return
                self.captured = captured
            self.frame_number = self.sent[cid]
        if msg.get("user_seq", 0) > self.activity.get("user_seq", 0):
            self.activity = {k: msg[k] for k in ("user_seq", "user_activity") if k in msg}
        self.receive({**msg, **self.activity})

    def start(self, device: str, fields: dict, timeout: float = 25) -> None:
        """Start on the device channel before there is an active screen session."""
        cmd = _command(device, "device", {**fields, "action": "screen_start", "state": "pending",
                                          "session": self.session}, timeout)
        self.start_device, self.start_id = device, cmd["id"]
        self.sent[cmd["id"]] = len(self.sent)
        self.sync.send("cmd", cmd)

    def send(self, fields: dict, timeout: float = 12) -> str:
        cmd = _command(self.device, "screen", {**fields, "session": self.session}, timeout)
        if not self.ended:
            self.sent.setdefault(cmd["id"], len(self.sent))
            self.sync.send("cmd", cmd)
        return cmd["id"]

    def context(self, timeout: float) -> dict | None:
        """Keep a requested context separate from the current action's frame."""
        cmd = _command(self.device, "screen", {"session": self.session, "action": "context"}, timeout)
        return _wait(self.sync, cmd, timeout, lambda m: m.get("session") == self.session)

    def close(self) -> None:
        self.ended = True
        self.stop()


def current(cmd: dict) -> bool:
    """Discard work that waited too long in an outbox or the desktop queue."""
    expiry = cmd.get("expires")
    return expiry is None or (isinstance(expiry, (int, float)) and expiry > time.time())


def listen_commands(sync: Sync, device: str, channel: str, receive: Callable[[dict], None],
                    session: Callable[[], str] | None = None) -> Callable:
    """Filter broadcasts before any command reaches a device handler."""
    def route(cmd: dict) -> None:
        if cmd.get("device") != device or cmd.get("channel") != channel or not current(cmd):
            return
        if channel == "screen" and (not session or not cmd.get("session") or cmd["session"] != session()):
            return
        receive(cmd)

    return sync.listen("cmd", route)


def brain(hello: Callable, context: Callable) -> None:
    """Recover the laptop session and pass idle context to the usual privacy gate."""
    sync = endpoint()

    def receive(msg: dict) -> None:
        if msg.get("device") != "laptop" or msg.get("channel") != "screen":
            return
        if msg.get("event") == "hello":
            hello(msg)
        elif msg.get("event") == "context":
            threading.Thread(target=context, args=(msg,), daemon=True).start()

    sync.listen("ctx", receive)
    if os.environ["VIOLA_SYNC"].strip().lower() == "firestore":
        sync.send("ctx", {"device": "laptop", "channel": "screen", "event": "discover"})


class Laptop:
    """Serialize starts and dispatch steps to the existing desktop session worker."""

    def __init__(self, sync: Sync, active: Callable, start: Callable) -> None:
        self.sync, self.active, self.start = sync, active, start
        self.inbox = queue.Queue()
        self.closed = threading.Event()
        self.starting = ""
        self.frame: dict = {}
        self.connected = getattr(sync, "connected", None)
        self.stops = [listen_commands(sync, "laptop", "device", self._begin),
                      listen_commands(sync, "laptop", "screen", self.inbox.put, self._session),
                      sync.listen("ctx", self._discover)]
        threading.Thread(target=self._run, daemon=True).start()
        threading.Thread(target=self._announce, daemon=True).start()

    @property
    def up(self) -> bool:
        return bool(self.connected and self.connected.is_set())

    def _session(self) -> str:
        live = self.active()
        return self.starting or (live.sid if live and not live.ended else "")

    def _begin(self, cmd: dict) -> None:
        """Queue even a very early Stop behind its start, then recheck the live session."""
        if cmd.get("action") == "screen_start" and cmd.get("session"):
            self.starting = cmd["session"]
            self.inbox.put(cmd)

    def _hello(self) -> None:
        self.sync.send("ctx", {"device": "laptop", "channel": "screen", "event": "hello",
                               "session": self._session()})

    def _discover(self, msg: dict) -> None:
        if msg.get("device") == "laptop" and msg.get("channel") == "screen" and msg.get("event") == "discover":
            self._hello()

    def _announce(self) -> None:
        """Tell a restarted hub which session survived the disconnect."""
        if self.connected is None:
            self._hello()
            return
        while not self.closed.is_set():
            if self.connected.wait(0.25):
                self._hello()
                while self.up and not self.closed.wait(0.1):
                    pass

    def _run(self) -> None:
        while (cmd := self.inbox.get()) is not None:
            try:
                if current(cmd):
                    self._dispatch(cmd)
            except Exception:
                logging.getLogger(__name__).warning("Laptop sync command failed")
            finally:
                if cmd["channel"] == "device" and self.starting == cmd["session"]:
                    self.starting = ""

    def _dispatch(self, cmd: dict) -> None:
        sid, action = cmd.get("session"), cmd.get("action")
        if cmd["channel"] == "device":
            try:
                self.start(cmd)
            except Exception:
                self.sync.send("state", {"device": "laptop:device", "channel": "device", "session": sid,
                                         "cmd_id": cmd["id"], "state": "failed", "error": "Takeover failed."})
            return
        live = self.active()
        if not live or live.ended or live.sid != sid:
            return
        if action == "context":
            threading.Thread(target=self._context, args=(live, cmd["id"]), daemon=True).start()
        elif action == "retry":
            # The transport deduplicates the original id. Only replay its cached answer.
            cached = live.ran.get(cmd.get("retry_id"))
            if cached:
                self.send({"t": "state", **cached})
        else:
            live.take(cmd)

    def _context(self, live, cid: str) -> None:
        try:
            data = live.context()
            if not live.ended and live is self.active():
                self.send({"t": "state", **data, "cmd_id": cid})
        except Exception:
            logging.getLogger(__name__).warning("Laptop context unavailable")

    def send(self, msg: dict) -> bool:
        """Publish a fresh event even for a second capture or a cached reply."""
        data = dict(msg)
        kind = data.pop("t")
        if kind == "context":
            self.sync.send("ctx", {**data, "event": "context", "device": "laptop", "channel": "screen"})
        else:
            # Named state replaces the full snapshot. Never merge across sessions.
            frame = self.frame
            if data.get("state") == "ended":
                self.frame = {}
            elif data.get("partial") and frame.get("session") == data.get("session"):
                data = {**frame, **data}
            elif data.get("state") in ("ready", "running"):
                if frame.get("session") != data.get("session") or data.get("captured", 0) >= frame.get("captured", 0):
                    self.frame = data
            self.sync.send("state", {**data, "device": "laptop:screen", "channel": "screen"})
        return True

    def close(self) -> None:
        self.closed.set()
        for stop in self.stops:
            stop()
        self.inbox.put(None)
