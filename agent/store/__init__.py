"""Choose the document store without loading either backend at import time."""

import os


def is_local() -> bool:
    """Read the setting after the calling process has loaded its environment."""
    mode = os.getenv("VIOLA_STORE", "").strip().lower()
    if mode not in ("", "firestore", "local"):
        raise ValueError("VIOLA_STORE must be firestore or local")
    return mode == "local"
