"""Only one Viola works on this screen at a time: two programs typing into the same window would fight over it.

The one that works keeps a small file open and locked. The lock belongs to the open file, so it is free again at once when that program
ends, also when it crashes. viola.exe opens the same file for itself alone, so it is kept out by this lock and the other way round.
"""
from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

import paths

BUSY = "The desktop is busy with a local Viola task."
_GUARD = threading.Lock()
_HELD: dict = {}  # this program's open file, and how many of its parts work


class Busy(RuntimeError):
    """Another Viola is working on this screen."""


def file() -> Path:
    """The same place for every Viola of this user, whatever folder it keeps its data in."""
    return Path(tempfile.gettempdir()) / paths.TAG / "desktop.lock"


def _lock(f) -> None:
    """Raises OSError when somebody else has it."""
    if os.name == "nt":
        import msvcrt

        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Lease:
    """One part of this program at work. The file is free when the last one is closed; closing twice does no harm."""

    def __init__(self) -> None:
        self.open = True

    def close(self) -> None:
        with _GUARD:
            if self.open:
                self.open = False
                _HELD["count"] -= 1
                if not _HELD["count"]:
                    _HELD.pop("file").close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def take() -> Lease:
    """Keep this until the work is over, then close it. Raises Busy when another Viola has the screen. In the same program a new
    task may begin while the one before it is still coming to its end, so that "stop" and a new command never wait."""
    with _GUARD:
        if not _HELD.get("count"):
            f = None
            try:
                file().parent.mkdir(exist_ok=True)
                f = file().open("a+b")
                _lock(f)
            except OSError as e:
                if f:
                    f.close()
                raise Busy(BUSY) from e
            _HELD.update(file=f, count=0)
        _HELD["count"] += 1
        return Lease()
