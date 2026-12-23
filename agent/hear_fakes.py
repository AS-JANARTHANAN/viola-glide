"""Stand-ins for the listening tests: a made-up microphone, live line, bar, Windows listener and speech model. No checks in here."""
from __future__ import annotations

import array
import math
import os
import tempfile
import threading
import time
from unittest import mock

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-hear-"), VIOLA_SCREEN_JOBS="0")

import viola_local  # noqa: E402,F401  (first: it chooses the local store)
import brains  # noqa: E402
import hear  # noqa: E402
import laptop_screen  # noqa: E402
import screen_agent  # noqa: E402
import screen_plan  # noqa: E402

fails = 0
SPEED = 25  # the made-up sound runs this much faster than real time


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if note or not ok else ""), flush=True)


def tone(seconds: float, loud: int) -> bytes:
    return array.array("h", [int(loud * math.sin(i / 6)) for i in range(int(seconds * hear.RATE))]).tobytes()


def sound(*parts):
    """A microphone that plays (seconds, loudness) parts, a piece at a time."""
    data = b"".join(tone(*p) for p in parts)

    def source(over):
        for i in range(0, len(data) - hear.STEP * 2, hear.STEP * 2):
            if over.is_set():
                return
            time.sleep(hear.STEP / hear.RATE / SPEED)
            yield data[i:i + hear.STEP * 2]
    return source


class Bar:
    def __init__(self) -> None:
        self.states, self.shown = [], []

    def mic(self, state, level=0.0) -> None:
        self.states.append(state)

    def words(self, text) -> None:
        self.shown.append(text)


class Line:
    """A live line that says these texts, one for every so many pieces of sound."""

    def __init__(self, says, every=8) -> None:
        self.says, self.every, self.dead = list(says), every, False

    def __call__(self, on_text):
        self.on_text, self.n, self.ends = on_text, 0, 0
        return self

    def send(self, _piece) -> None:
        self.n += 1
        if self.n % self.every == 0 and self.says:
            self.on_text(self.says.pop(0), False)

    def end(self) -> None:
        self.ends += 1

    def close(self) -> None:
        pass


def take(source, live=lambda on_text: None, words="", go=True):
    """Run one take to its end: ([(words, problem)], early parts, bar)."""
    got, early, bar = [], [], Bar()
    with mock.patch.object(brains, "hear", lambda wav: words):
        t = hear.Take(bar, lambda text, problem, more: (got.append((text, problem)), more and go)[1], early.append, source=source, live=live)
        end = time.time() + 6
        while bar.states[-1:] != ["ready"] and time.time() < end:
            time.sleep(0.01)
    return got, early, bar, t


def no_mic(_over):
    raise hear.NoMicrophone(hear.NO_MIC)
    yield b""


class Session:
    """Just enough of the takeover to give it a phrase."""

    asking, sid = {"id": "1", "kind": "action"}, "s"
    _heard, _early = laptop_screen.Session._heard, laptop_screen.Session._early

    def __init__(self) -> None:
        self.indicator = mock.Mock()

# --- Windows' own ears: what counts, and when ---
import pc_ears  # noqa: E402


class FakeEars(pc_ears.Ears):
    """The listener without its program: it hears these results, each after so many pieces of sound."""

    def __init__(self, *results) -> None:
        self.names, self.results, self.n, self.told = {"Chrome": "Google Chrome", "Blender": "Blender 5.2", "resolve": "resolve"}, list(results), 0, 0
        self.reset()

    def send(self, piece, stopped=False) -> None:
        self.n, self.told = self.n + bool(piece), self.told + stopped
        while self.results and self.results[0][0] <= self.n:
            self._heard(self.results.pop(0)[1])

    def close(self) -> None:
        pass


def said(kind, text, sure, final=True):
    return {"kind": kind, "text": text, "sure": sure, "final": final}


def local(source, *results, keys=False, playing=False):
    """One long listening with Windows' ears: (commands done, early parts, bar)."""
    done, early, bar, pc = [], [], Bar(), FakeEars(*results)
    bar.missed = lambda text: bar.shown.append("?" + text)
    with mock.patch.object(brains, "ears", lambda: ["groq:x"] if keys else []), mock.patch.object(brains, "hear", lambda wav: "from the key"):
        t = hear.Take(bar, lambda text, problem, more: (done.append(text or problem), more)[1], early.append, source=source, live=lambda f: None,
                      stay=True, pc=lambda: pc, speaker=mock.Mock(playing=playing))
        t.over.wait(14)
        time.sleep(0.05)
    return done, early, bar, pc


def over_film(words) -> list:
    """What goes on to Glide when the key heard this while the PC plays a film."""
    done = []
    with mock.patch.object(brains, "ears", lambda: ["groq:x"]), mock.patch.object(brains, "hear", side_effect=[words] * 9):
        t = hear.Take(Bar(), lambda text, problem, more: (done.append(text or problem), more)[1], source=sound((1.0, 40), (1.0, 6000), (3.5, 40)),
                      live=lambda f: None, stay=True, pc=lambda: FakeEars(), speaker=mock.Mock(playing=True))
        t.over.wait(14)
    return [x for x in done if x not in (hear.BLOCKED, hear.NO_WORDS)]


one = sound((1.0, 40), (1.0, 6000), (3.5, 40))
two = sound((1.0, 40), (1.0, 6000), (1.0, 40), (1.0, 6000), (3.5, 40))
shut = (42, said("command", "close everything except Chrome", 0.9))

# --- The speech model on this PC ---
import voice_model  # noqa: E402
apps = ["DaVinci Resolve", "Google Chrome", "Blender 5.2", "Visual Studio Code"]


class FakeModel:
    """The model without its program: these words for more and more sound."""

    def __init__(self, *said) -> None:
        self.said, self.ready, self.dead = list(said), mock.Mock(), False

    def hear(self, _sound: bytes) -> str:
        return self.said.pop(0) if len(self.said) > 1 else self.said[0]


def own(source, *said):
    """One long listening with the speech model: (phrases done, early parts, bar)."""
    done, early, bar, model = [], [], Bar(), FakeModel(*said)
    bar.missed = lambda text: bar.shown.append("?" + text)
    with mock.patch.object(brains, "ears", lambda: []):
        t = hear.Take(bar, lambda text, problem, more: (done.append(text or problem), more)[1], early.append, source=source,
                      live=lambda f: voice_model.Line(f, model, apps), stay=True, pc=lambda: None, speaker=mock.Mock(playing=False))
        t.over.wait(14)
        time.sleep(0.05)
    return done, early, bar


# --- Glide is on: whatever goes wrong, it listens again ---
def goes_on(source, *results, keys=False, heard=None, live=lambda f: None):
    """One long listening in which something goes wrong: (commands done, problems told, bar)."""
    done, told, bar = [], [], Bar()
    bar.missed = lambda text: None
    with mock.patch.object(brains, "ears", lambda: ["groq:x"] if keys else []), mock.patch.object(brains, "hear", side_effect=heard), \
            mock.patch.object(hear, "AGAIN", 0.05):
        t = hear.Take(bar, lambda text, problem, more: ((done if text else told).append(text or problem), more)[1], source=source, live=live,
                      stay=True, pc=lambda: FakeEars(*results), speaker=mock.Mock(playing=False))
        t.over.wait(20)
        time.sleep(0.05)
    return done, told, bar


def in_turn(*sources):
    """A microphone that is another one each time it is opened."""
    left = list(sources)
    return lambda over: left.pop(0)(over) if len(left) > 1 else left[0](over)


def stalls(over):
    yield from sound((0.5, 40))(over)
    yield b""
twice = sound((1.0, 40), (1.0, 6000), (1.5, 40), (1.0, 6000), (1.5, 40))


class Bare(laptop_screen.Session):
    """The part of the takeover that owns the microphone."""

    def __init__(self) -> None:
        self.ended, self.said, self.asking, self.speaker = False, ("", 0.0), None, mock.Mock()
        self.indicator, self.mic, self.mic_lock = mock.Mock(), None, threading.Lock()


def begins(goal: str, setting: str) -> bool:
    """Does Glide listen after it was started like this?"""
    b = Bare()
    with mock.patch.dict(os.environ, VIOLA_LISTEN=setting), mock.patch.object(hear, "can", lambda: True), mock.patch.object(b, "_mic") as mic:
        b._listen_from_the_start(goal)
        time.sleep(0.05)
    return mic.call_args == mock.call("start")

def finish() -> None:
    """The last line of each of these files."""
    print(f"\n{fails} failed", flush=True)
    os._exit(1 if fails else 0)
