"""Expose the selected backend's own client, types, decorators and sentinels."""

from . import is_local


def __getattr__(name):
    """Forward lazily so local installations never need the Firebase SDK."""
    if name.startswith("__"):
        raise AttributeError(name)
    if is_local():
        from . import local as backend
    else:
        from firebase_admin import firestore as backend
    return getattr(backend, name)
