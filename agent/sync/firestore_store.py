"""Optional Firestore transport under the same owner document as wa_tools."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from functools import cached_property

from .base import Stop, Sync, check_message


def _key(value: str) -> str:
    """Keep arbitrary device names and ids inside a single document path."""
    return hashlib.sha256(value.encode()).hexdigest()


class FirestoreSync(Sync):
    def __init__(self) -> None:
        super().__init__()
        self._sender = uuid.uuid4().hex

    @cached_property
    def _backend(self):
        """Reuse the existing Firebase initialization only on the first operation."""
        from firebase_admin import firestore
        from google.api_core.exceptions import AlreadyExists

        if __package__ == "sync":  # launched from agent/
            from wa_tools import database
        else:
            from ..wa_tools import database

        db = database()
        root = db.collection("status").document(os.environ["VIOLA_PUSH_TOPIC"])
        return db, root, firestore, AlreadyExists

    def _publish(self, kind: str, msg: dict) -> None:
        """Create an immutable event and replace its snapshot in the same commit."""
        db, root, firestore, conflict = self._backend
        event = root.collection("sync_" + kind).document(_key(msg["id"]))
        payload = json.dumps(msg, separators=(",", ":"))
        batch = db.batch()
        batch.create(event, {"sent": firestore.SERVER_TIMESTAMP, "sender": self._sender, "payload": payload})
        if kind == "state" and "device" in msg:
            ref = root.collection("sync_snapshots").document(_key(msg["device"]))
            batch.set(ref, {"payload": payload})
        try:
            batch.commit()
        except conflict:
            # A retry must not replace a newer device snapshot.
            pass

    def _watch(self, kind: str) -> Stop:
        """Use server time to avoid replaying stale commands on the initial snapshot."""
        _, root, firestore, _ = self._backend
        since = root.get().read_time
        query = root.collection("sync_" + kind).where(filter=firestore.FieldFilter("sent", ">", since))

        def changed(_docs, changes, _time) -> None:
            for change in changes:
                if change.type.name != "ADDED":
                    continue
                data = change.document.to_dict() or {}
                if data.get("sender") == self._sender:
                    continue
                try:
                    msg = json.loads(data["payload"])
                    check_message(kind, msg)
                except (KeyError, TypeError, ValueError):
                    continue
                with self._lock:
                    if not self._claim(msg["id"]):
                        continue
                self._notify(kind, msg)

        return query.on_snapshot(changed).unsubscribe

    def get_state(self, device: str) -> dict | None:
        _, root, _, _ = self._backend
        data = root.collection("sync_snapshots").document(_key(device)).get().to_dict()
        return json.loads(data["payload"]) if data else None
