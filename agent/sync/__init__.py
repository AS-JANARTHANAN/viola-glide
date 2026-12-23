"""Select one sync transport without importing dependencies of the others."""

from __future__ import annotations

import os

from .base import NoSync, Sync


def open_sync(kind: str | None = None, *, host: str | None = None,
              bind: str | None = None, port: int | None = None) -> Sync:
    """Open the brain's hub by default. Pass host on a connecting device."""
    choice = (kind if kind is not None else os.getenv("VIOLA_SYNC", "lan")).strip().lower()
    if choice == "none":
        return NoSync()
    if choice == "firestore":
        from .firestore_store import FirestoreSync

        return FirestoreSync()
    if choice == "lan":
        from .lan import PORT, Client, Server

        if port is None:
            port = int(os.getenv("VIOLA_SYNC_PORT", str(PORT)))
        if host is not None:
            return Client(host, port=port)
        return Server(bind=bind, port=port)
    raise ValueError("VIOLA_SYNC must be lan, firestore or none")
