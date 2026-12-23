"""Whole sentences written down on this PC: NVIDIA's Parakeet v3 speech model, run on the processor by sherpa-onnx.

No key, and nothing that is said leaves the PC. The model understands English and 24 other European languages. It runs in a program
of its own (python voice_model.py), so trouble in it never stops Glide:
in: four bytes (how many follow), then sound (16 kHz, 16 bit, mono). Out: one line of JSON per piece of sound, {"text", "took"}.
"""
from __future__ import annotations

import array
import ctypes
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from ctypes import c_char_p, c_float, c_int32, c_void_p
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # as a program of its own, the app's Python doesn't look here
import paths  # noqa: E402

RATE = 16000
FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
REPO = "https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/resolve/47ae16ffe8296c615b38407145d645adf5f9e8c0/"
WHEEL = ("https://files.pythonhosted.org/packages/17/1c/c257f40d17c228c627961f7d65fbb2aa4397c7393cb6779b99eeb32f9947/"
         "sherpa_onnx_core-2.0.4-py3-none-win_amd64.whl")
DLLS = ("onnxruntime.dll", "sherpa-onnx-c-api.dll")
PARTS = {  # what is fetched, once, when the user asks for it: size and SHA-256
    "program.whl": (WHEEL, 18346926, "c4ae7a06bedc35b52f1278c2dbddd5d33758ae0573a11357bcf87577c8502574"),
    FILES[3]: (REPO + FILES[3], 93939, "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d"),
    FILES[2]: (REPO + FILES[2], 6355277, "cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98"),
    FILES[1]: (REPO + FILES[1], 11845274, "0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5"),
    FILES[0]: (REPO + FILES[0], 653312901, "269c3819b33395c9a85b68afa6378d76cb52ccb2f38cb9e657285c23e0a1ebe8"),
}
ALL = sum(size for _u, size, _h in PARTS.values())
THREADS = 4  # more isn't faster, and the PC has other things to do


def _struct(name: str, spec: str) -> type:
    """A C structure from "p field" (text), "i field" (whole number), "f field" (number) and nested ones by name."""
    kinds = {"p": c_char_p, "i": c_int32, "f": c_float, "v": c_void_p, **_MADE}
    _MADE[name] = type(name, (ctypes.Structure,), {"_fields_": [(f, kinds[k]) for k, f in (x.split() for x in spec.split(","))]})
    return _MADE[name]


def _blank(n: int, kind: str = "p") -> str:
    return ",".join(f"{kind} x{i}" for i in range(n))


# The settings of sherpa-onnx 2.0.4 (sherpa-onnx/c-api/c-api.h), field by field: another version needs another look at that file.
_MADE: dict = {}
_struct("Features", "i rate,i size")
_struct("Transducer", "p encoder,p decoder,p joiner")
for _n in range(1, 4):
    _struct(f"Texts{_n}", _blank(_n))
_struct("Whisper", "p a,p b,p c,p d,i e,i f,i g")
_struct("Sense", "p a,p b,i c")
_struct("Moonshine", _blank(5))
_struct("Canary", "p a,p b,p c,p d,i e")
_struct("FunAsr", "p a,p b,p c,p d,p e,p f,i g,f h,f i,i j,p k,i l,p m")
_struct("Qwen", "p a,p b,p c,p d,i e,i f,f g,f h,i i,p j")
_struct("Cohere", "p a,p b,p c,i d,i e")
_struct("Kaldi", "p a")
_struct("Model", "Transducer transducer,Texts1 paraformer,Texts1 nemo,Whisper whisper,Texts1 tdnn,p tokens,i threads,i debug,p provider,p type,p unit,p vocab,p tele,"
        "Sense sense,Moonshine moonshine,Texts2 fire,Texts1 dolphin,Texts1 zip,Canary canary,Texts1 wenet,Texts1 omni,Texts1 med,FunAsr fun,Texts1 firectc,Qwen qwen,"
        "Cohere cohere,Texts1 bert,Kaldi kaldi")
_struct("Lm", "p model,f scale")
_struct("Fst", "p graph,i active")
Config = _struct("Config", "Features features,Model model,Lm lm,p method,i paths,p hotwords,f hotwords_score,p fsts,p fars,f blank,Texts3 same,Fst fst")


class Model:
    """The loaded model. hear() writes down one piece of sound."""

    def __init__(self, program: Path, folder: Path) -> None:
        os.add_dll_directory(str(program))
        self.lib = lib = ctypes.CDLL(str(program / "sherpa-onnx-c-api.dll"))
        for name, back, takes in (("CreateOfflineRecognizer", c_void_p, [ctypes.POINTER(Config)]), ("CreateOfflineStream", c_void_p, [c_void_p]),
                                  ("AcceptWaveformOffline", None, [c_void_p, c_int32, c_void_p, c_int32]), ("DecodeOfflineStream", None, [c_void_p, c_void_p]),
                                  ("GetOfflineStreamResult", c_void_p, [c_void_p]), ("DestroyOfflineRecognizerResult", None, [c_void_p]),
                                  ("DestroyOfflineStream", None, [c_void_p])):
            call = getattr(lib, "SherpaOnnx" + name)
            call.restype, call.argtypes = back, takes
        c = Config()
        c.features.rate, c.features.size = RATE, 80
        t = c.model.transducer
        t.encoder, t.decoder, t.joiner, c.model.tokens = (str(folder / n).encode() for n in FILES)
        c.model.threads, c.model.provider, c.model.type, c.method = THREADS, b"cpu", b"nemo_transducer", b"greedy_search"
        self.it = lib.SherpaOnnxCreateOfflineRecognizer(ctypes.byref(c))
        if not self.it:
            raise RuntimeError("the speech model didn't load")

    def hear(self, sound: bytes) -> str:
        lib = self.lib
        wave = array.array("f", (v / 32768 for v in array.array("h", sound)))
        stream = lib.SherpaOnnxCreateOfflineStream(self.it)
        try:
            lib.SherpaOnnxAcceptWaveformOffline(stream, RATE, wave.buffer_info()[0], len(wave))
            lib.SherpaOnnxDecodeOfflineStream(self.it, stream)
            got = lib.SherpaOnnxGetOfflineStreamResult(stream)
            text = (ctypes.cast(got, ctypes.POINTER(c_char_p))[0] or b"").decode("utf-8", "replace")
            lib.SherpaOnnxDestroyOfflineRecognizerResult(got)
            return " ".join(text.split())
        finally:
            lib.SherpaOnnxDestroyOfflineStream(stream)


def work(program: Path, folder: Path) -> None:
    """The program itself: answers piece by piece until its input ends."""
    say = lambda m: (sys.stdout.write(json.dumps(m) + "\n"), sys.stdout.flush())  # noqa: E731
    t = time.time()
    model = Model(program, folder)
    model.hear(bytes(RATE * 2))  # the first one is slow
    say({"ready": True, "took": round(time.time() - t, 2)})
    while len(head := sys.stdin.buffer.read(4)) == 4:
        sound = sys.stdin.buffer.read(int.from_bytes(head, "little"))
        t = time.time()
        say({"text": model.hear(sound), "took": round(time.time() - t, 3)})


# --- In Viola itself -------------------------------------------------------------------------------------------------

def home() -> Path:
    return paths.data("voice")


def there() -> bool:
    """Is the model on this PC, whole? (The check sums were compared when it was fetched.)"""
    return all((home() / n).is_file() and (home() / n).stat().st_size == PARTS[n][1] for n in FILES) and all((home() / d).is_file() for d in DLLS)


_get: dict = {"done": 0, "text": "", "on": False, "stop": False}


def state() -> dict:
    """For Settings: is it there, is it being fetched, how far, and what went wrong."""
    return {"there": there(), "busy": _get["on"], "part": round(_get["done"] / ALL, 3), "text": _get["text"], "mb": round(ALL / 1e6)}


def fetch() -> None:
    """Start fetching what is missing. A part gets its name only after its check sum was right."""
    if not _get["on"] and not there():
        _get.update(on=True, stop=False, done=0, text="")
        threading.Thread(target=_fetch, name="viola-voice-model", daemon=True).start()


def _fetch() -> None:
    import httpx

    try:
        home().mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(home()).free < ALL * 1.2:
            raise RuntimeError("There isn't enough room on this drive. It needs about 1 GB.")
        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(30.0)) as web:
            for name, (url, size, right) in PARTS.items():
                to, part = home() / name, home() / (name + ".part")
                if not (to.is_file() and to.stat().st_size == size):
                    begun, told = _get["done"], hashlib.sha256()
                    with web.stream("GET", url) as r, part.open("wb") as f:
                        r.raise_for_status()
                        for piece in r.iter_bytes(1 << 20):
                            if _get["stop"]:
                                raise RuntimeError("")
                            f.write(piece)
                            told.update(piece)
                            _get["done"] += len(piece)
                            if _get["done"] - begun > size:
                                break
                    if told.hexdigest() != right:
                        raise RuntimeError("A downloaded part isn't the right one. Please try again.")
                    os.replace(part, to)
                    _get["done"] = begun
                _get["done"] += size
        with zipfile.ZipFile(home() / "program.whl") as z:
            for d in DLLS:
                (home() / (d + ".part")).write_bytes(z.read("sherpa_onnx/lib/" + d))
                os.replace(home() / (d + ".part"), home() / d)
        (home() / "program.whl").unlink()
    except RuntimeError as e:
        _get["text"] = str(e)
    except (OSError, httpx.HTTPError, zipfile.BadZipFile, KeyError) as e:
        print(f"[voice] {type(e).__name__}: {str(e)[:120]}", flush=True)
        _get["text"] = "The download stopped. Check the internet connection and try again."
    finally:
        for left in home().glob("*.part"):
            left.unlink(missing_ok=True)
        _get["on"] = False


def remove() -> None:
    """Take the model off this PC again."""
    _get["stop"] = True
    release()
    for n in (*FILES, *DLLS, "program.whl"):
        try:
            (home() / n).unlink(missing_ok=True)
        except OSError:
            _get["text"] = "Stop Glide first, then remove it."


class Writer:
    """The model's own program, running while Glide is on."""

    def __init__(self) -> None:
        self.lock, self.ready, self.dead = threading.Lock(), threading.Event(), False
        exe = Path(sys.executable).with_name("python.exe")
        self.proc = subprocess.Popen([str(exe if exe.is_file() else sys.executable), str(Path(__file__).resolve()), str(home()), str(home())],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._wake, name="viola-voice-wake", daemon=True).start()

    def _wake(self) -> None:
        with self.lock:
            m = self._answer()
        if m.get("ready"):
            print(f"[voice] ready in {m['took']}s", flush=True)
        self.ready.set()

    def _answer(self) -> dict:
        try:
            return json.loads(self.proc.stdout.readline() or b"null") or self._gone()
        except (OSError, ValueError):
            return self._gone()

    def _gone(self) -> dict:
        self.dead = True
        return {}

    def hear(self, sound: bytes) -> str:
        """The words in this sound; "" when the program is gone."""
        with self.lock:
            if self.dead:
                return ""
            try:
                self.proc.stdin.write(len(sound).to_bytes(4, "little") + sound)
                self.proc.stdin.flush()
            except OSError:
                self._gone()
                return ""
            return str(self._answer().get("text") or "")

    def close(self) -> None:
        self.dead = True
        try:
            self.proc.kill()
            self.proc.wait(3)
        except (OSError, subprocess.TimeoutExpired):
            pass


_writer: Writer | None = None
_died = [0]  # how often it stopped by itself: after three times it stays off until Viola starts again


def writer() -> Writer | None:
    """The running model, started when it isn't; None when it isn't on this PC."""
    global _writer
    if not there():
        return None
    if _writer and _writer.dead:
        _died[0] += 1
        _writer = None
    if not _writer and _died[0] < 3:
        _writer = Writer()
    return _writer


def release() -> None:
    global _writer
    if _writer:
        _writer.close()
    _writer = None


def right_names(text: str, names: list[str]) -> str:
    """Names of programs as they are written, where the model wrote what it heard: "OpenDabincy Resolve" is "Open DaVinci Resolve"."""
    text = re.sub(r"[.,] (And|Then|But|Or)\b", lambda m: " " + m[1].lower(), text)  # he only took a breath
    text = re.sub(r"^(Open|Close|Start|Launch)(?=[A-Z])", r"\1 ", text)
    words, plain = text.split(), lambda t: re.sub(r"[^a-z0-9]", "", t.lower())  # noqa: E731
    for name in names:
        want, n = plain(name), len(name.split())
        if n < 2 or len(want) < 9:
            continue
        spans = [(i, i + size) for size in range(max(1, n - 1), n + 3) for i in range(len(words) - size + 1) if plain(words[i + size - 1])[-4:] == want[-4:]]
        like = lambda span: difflib.SequenceMatcher(None, plain("".join(words[span[0]:span[1]])), want).ratio()  # noqa: E731
        best = max(spans, key=like, default=None)
        if best and 0.76 <= like(best) < 1:
            end = re.search(r"[.,!?]*$", words[best[1] - 1])[0]
            words[best[0]:best[1]] = [*name.split()[:-1], name.split()[-1] + end]
    return " ".join(words)


class Line:
    """One listening through the model: like a live line of a provider, the words come while the user still speaks. The sound since
    the phrase began is read again and again, a quarter of a second apart."""

    own = True  # on this PC: nothing of an earlier phrase comes late

    def __init__(self, on_text, model: Writer, names: list[str] = ()) -> None:
        self.on_text, self.model, self.names = on_text, model, list(names)
        self.kept, self.phrase, self.fresh, self.talking, self.over = [], 0, 0, True, False
        self.more = threading.Condition()
        threading.Thread(target=self._read, name="viola-voice-line", daemon=True).start()

    @property
    def dead(self) -> bool:
        return self.model.dead

    def send(self, piece: bytes) -> None:
        with self.more:
            self.kept.append(piece)
            self.fresh += 1
            if not self.talking:
                self.kept = self.kept[-7:]  # nobody speaks: only what may be the start of the next word
            elif self.fresh >= 5:
                self.more.notify()

    def end(self) -> None:
        """The phrase is over: the next one begins."""
        with self.more:
            self.kept, self.phrase, self.fresh, self.talking = [], self.phrase + 1, 0, False

    def close(self) -> None:
        with self.more:
            self.over = True
            self.more.notify()

    def _read(self) -> None:
        self.model.ready.wait(20)
        while not self.over and not self.model.dead:
            with self.more:
                self.more.wait_for(lambda: self.over or self.talking and self.fresh >= 5, 1.0)
                if self.over or not self.talking or self.fresh < 5:
                    continue
                sound, mine, self.fresh = b"".join(self.kept), self.phrase, 0
            text = right_names(self.model.hear(sound).rstrip(". "), self.names)
            if text and mine == self.phrase and not self.over:
                self.on_text(text, False)


if __name__ == "__main__":
    work(Path(sys.argv[1]), Path(sys.argv[2]))
