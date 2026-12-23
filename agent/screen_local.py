"""The short way between a live call (viola_agent.py) and the brain (screen_agent.py): both run on the same server, so
commands, answers and what the screen shows go over a local socket (about 1 ms) instead of through Firestore (1.3-2 s,
and counted on the free plan). Only this user can open the socket; nothing listens on the network.

One JSON object per line.  call -> brain: hello, act (do this now), job (a longer task), set (stop, yes/no, said...).
brain -> call: res (what an act led to), upd (a task's news), ctx (what he has on his screen now).
Firestore stays the fallback: the call uses it whenever this line is down.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
from pathlib import Path

import paths
from typing import Callable

PATH = os.getenv("VIOLA_CALL_SOCKET") or str(paths.data(".call.sock"))
PORT = int(os.getenv("VIOLA_CALL_PORT", "8792"))  # only where there are no unix sockets (tests on Windows), loopback only
UNIX = hasattr(socket, "AF_UNIX") and os.name != "nt"
MAX_LINE = 8 * 1024 * 1024


class Server:
    """The brain's end: any number of calls, each known by its room."""

    def __init__(self) -> None:
        self.on_message: Callable[[str, dict], None] = lambda room, m: None
        self._calls: dict[str, socket.socket] = {}
        self._lock = threading.Lock()

    def start(self) -> None:
        if UNIX:
            Path(PATH).unlink(missing_ok=True)
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            old = os.umask(0o177)
            try:
                s.bind(PATH)
            finally:
                os.umask(old)
        else:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", PORT))
        s.listen(4)

        def accept() -> None:
            while True:
                c, _ = s.accept()
                threading.Thread(target=self._serve, args=(c,), name="viola-call", daemon=True).start()
        threading.Thread(target=accept, name="viola-calls", daemon=True).start()

    def _serve(self, c: socket.socket) -> None:
        room = ""
        try:
            for line in c.makefile("r", encoding="utf-8"):
                m = json.loads(line)
                if m.get("t") == "hello":
                    room = str(m.get("room") or "")
                    with self._lock:
                        self._calls[room] = c
                if room:
                    try:
                        self.on_message(room, m)
                    except Exception as e:  # noqa: BLE001
                        print(f"[screen] call line: {type(e).__name__}: {str(e)[:120]}", flush=True)
        except (OSError, ValueError):
            pass
        finally:
            with self._lock:
                gone = self._calls.get(room) is c
                if gone:
                    del self._calls[room]
            c.close()
            if gone:
                self.on_message(room, {"t": "gone"})

    def has(self, room: str) -> bool:
        return room in self._calls

    def send(self, room: str, m: dict) -> bool:
        with self._lock:
            c = self._calls.get(room)
            if c is None:
                return False
            try:
                c.sendall((json.dumps(m, ensure_ascii=False, default=str) + "\n").encode())
                return True
            except OSError:
                return False

    def send_all(self, m: dict) -> None:
        for room in list(self._calls):
            self.send(room, m)


class Line:
    """The call's end (asyncio). ask() waits for the answer to one act; everything else arrives at on_message."""

    def __init__(self, room: str, on_message: Callable[[dict], None]) -> None:
        self.room, self.on_message = room, on_message
        self._w: asyncio.StreamWriter | None = None
        self._waiting: dict[str, asyncio.Future] = {}
        self._task: asyncio.Task | None = None
        self._n = 0

    @property
    def up(self) -> bool:
        return self._w is not None

    async def start(self, wait: float = 1.0) -> bool:
        self._task = asyncio.create_task(self._loop())
        for _ in range(int(wait / 0.05)):
            if self.up:
                return True
            await asyncio.sleep(0.05)
        return self.up

    def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _loop(self) -> None:
        pause = 0.3
        while True:
            try:
                r, w = await (asyncio.open_unix_connection(PATH, limit=MAX_LINE) if UNIX
                              else asyncio.open_connection("127.0.0.1", PORT, limit=MAX_LINE))
                w.write((json.dumps({"t": "hello", "room": self.room}) + "\n").encode())
                await w.drain()
                self._w, pause = w, 0.3
                while line := await r.readline():
                    m = json.loads(line)
                    fut = self._waiting.pop(m.get("id"), None) if m.get("t") == "res" else None
                    if fut and not fut.done():
                        fut.set_result(m)
                    else:
                        self.on_message(m)
            except (OSError, ValueError):
                pass
            self._w = None
            for fut in self._waiting.values():  # the brain restarted: don't let her wait for an answer that won't come
                if not fut.done():
                    fut.set_result({"text": "The connection to the laptop was lost for a moment; say it again.", "speak": True})
            self._waiting.clear()
            await asyncio.sleep(pause)
            pause = min(5.0, pause * 2)

    def send(self, m: dict) -> bool:
        if self._w is None:
            return False
        self._w.write((json.dumps(m, ensure_ascii=False) + "\n").encode())
        return True

    async def ask(self, m: dict, timeout: float = 25.0) -> dict | None:
        """None when the line is down; a late answer arrives as a message instead."""
        self._n += 1
        ident = f"{self.room}-{self._n}"
        fut = self._waiting[ident] = asyncio.get_running_loop().create_future()
        if not self.send({**m, "id": ident}):
            self._waiting.pop(ident, None)
            return None
        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout)
        except asyncio.TimeoutError:
            self._waiting.pop(ident, None)
            return {"text": "Still working on it; you'll be told when it's done.", "speak": False}
