"""Shared message rules for the brain and its devices."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from copy import deepcopy

SEEN_LIMIT = 50_000  # ids remembered for run-once; a repeat older than this is far past any retry

KINDS = ("cmd", "state", "job", "ctx")
Callback = Callable[[dict], None]
Stop = Callable[[], None]


def check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise ValueError("Unknown sync message kind")


def check_message(kind: str, msg: dict) -> None:
    """Validate incoming messages before using their ids or updating state."""
    check_kind(kind)
    if not isinstance(msg, dict) or not isinstance(msg.get("id"), str) or not msg["id"]:
        raise ValueError("A sync message needs a non-empty string id")
    if kind == "state" and "device" in msg:
        if not isinstance(msg["device"], str) or not msg["device"]:
            raise ValueError("State needs a non-empty device name")


class Sync(ABC):
    """Send JSON events and keep the latest state of each device."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._listeners: dict[str, list[Callback]] = {kind: [] for kind in KINDS}
        self._stops: dict[str, Stop] = {}
        self._seen: set[str] = set()
        self._seen_order: deque[str] = deque()  # oldest first, so a long-running brain forgets old ids
        self._closed = False

    @property
    def client_id(self) -> str | None:
        """Use the Firestore sender id for replies. A LAN hub has no client id."""
        return getattr(self, "_sender", None)

    def send(self, kind: str, msg: dict) -> str:
        """Freeze the caller's data now, even when delivery must wait."""
        if not isinstance(msg, dict):
            raise TypeError("Expected a JSON object")
        data = json.loads(json.dumps(msg, allow_nan=False))
        data.setdefault("id", uuid.uuid4().hex)
        check_message(kind, data)
        if self._closed:
            raise RuntimeError("Sync is closed")
        self._publish(kind, data)
        return data["id"]

    @abstractmethod
    def _publish(self, kind: str, msg: dict) -> None:
        """Deliver a validated message to the transport."""

    def listen(self, kind: str, callback: Callback) -> Stop:
        """Share one watch per kind and return an idempotent unsubscribe function."""
        check_kind(kind)
        with self._lock:
            if self._closed:
                raise RuntimeError("Sync is closed")
            listeners = self._listeners[kind]
            if not listeners:
                self._stops[kind] = self._watch(kind)
            listeners.append(callback)
        stopped = False

        def stop() -> None:
            nonlocal stopped
            with self._lock:
                if stopped or self._closed:
                    return
                stopped = True
                listeners.remove(callback)
                if listeners:
                    return
                unsubscribe = self._stops.pop(kind)
            unsubscribe()

        return stop

    def _watch(self, kind: str) -> Stop:
        """LAN already receives events on its socket."""
        return lambda: None

    def _claim(self, ident: str) -> bool:
        """Claim an id under the transport lock before forwarding or running it."""
        if self._closed or ident in self._seen:
            return False
        self._seen.add(ident)
        self._seen_order.append(ident)
        if len(self._seen_order) > SEEN_LIMIT:
            self._seen.discard(self._seen_order.popleft())
        return True

    def _notify(self, kind: str, msg: dict) -> None:
        """Run callbacks outside the transport lock with separate copies."""
        if "to_client" in msg and (not self.client_id or msg["to_client"] != self.client_id):
            return
        with self._lock:
            listeners = self._listeners[kind].copy()
        for callback in listeners:
            try:
                callback(deepcopy(msg))
            except Exception:
                # Callback exceptions may include private screen contents.
                logging.getLogger(__name__).warning("Sync listener failed for %s", kind)

    def put_state(self, device: str, state: dict) -> None:
        """Publish a replacement snapshot as a state event."""
        self.send("state", {**state, "device": device})

    @abstractmethod
    def get_state(self, device: str) -> dict | None:
        """Return a copy of the latest snapshot, or None if unknown."""

    def close(self) -> None:
        """Release active watches and stop accepting messages."""
        with self._lock:
            self._closed = True
            stops = list(self._stops.values())
            self._stops.clear()
            for callbacks in self._listeners.values():
                callbacks.clear()
        for stop in stops:
            stop()


class NoSync(Sync):
    """Disable communication while keeping the same caller interface."""

    def _publish(self, kind: str, msg: dict) -> None:
        pass

    def get_state(self, device: str) -> None:
        return None
