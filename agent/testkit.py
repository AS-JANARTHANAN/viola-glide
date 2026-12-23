"""What the small test files share. Importing it first gives a test a data folder of its own, no key, no screen,
no microphone and no internet, so a test can never touch the user's own files or spend anything."""
from __future__ import annotations

import atexit
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

DATA = Path(tempfile.mkdtemp(prefix="viola-test-"))
atexit.register(shutil.rmtree, DATA, ignore_errors=True)
for name in [n for n in os.environ if n.endswith("_API_KEY") or n.startswith(("VIOLA_", "GOOGLE_", "FIREBASE_"))]:
    del os.environ[name]
os.environ.update(VIOLA_DATA=str(DATA), VIOLA_TAG="ViolaTest", VIOLA_SCREEN_JOBS="0", VIOLA_LISTEN="0", VIOLA_STORE="local",
                  VIOLA_STORE_PATH=str(DATA / "viola.db"), VIOLA_PUSH_TOPIC="test-space", VIOLA_SYNC="none")
sys.path.insert(0, str(Path(__file__).resolve().parent))
_connect = socket.socket.connect


def _only_here(self, address):
    """A test may talk to a server it started itself, never to the internet."""
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"a test tried to reach {address[0]}")
    return _connect(self, address)


socket.socket.connect = _only_here


def account():
    """The document that holds everything of this (empty) account."""
    import wa_tools

    return wa_tools._me()


def wipe(*collections: str) -> None:
    """Empty some collections of the account, so each check starts clean."""
    for c in collections:
        for d in account().collection(c).get():
            d.reference.delete()


class Clock:
    """Stands in for the time module: sleeping takes no time, but the clock moves on. `each` runs after every sleep."""

    def __init__(self, start: float = 1_000_000.0, each=None) -> None:
        self.at, self.slept, self.each = start, [], each

    def time(self) -> float:
        return self.at

    monotonic = perf_counter = time

    def sleep(self, seconds: float) -> None:
        self.at += seconds
        self.slept.append(seconds)
        if self.each:
            self.each()
