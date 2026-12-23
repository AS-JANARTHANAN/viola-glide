"""The microphone in the Glide bar: what the user says, turned into tasks while they speak.

While Glide is on and the bar says "Listening", it listens; a touch on the bar ends that (then the user types), and when the box
closes it listens again. Nothing that goes wrong ends it: a lost microphone is opened again, a refused phrase is only that phrase. Windows itself hears the short commands and the names of the programs (pc_ears.py): no key, and nothing
leaves the PC. The rest of what is said goes, only while somebody speaks, to live transcription with a Gemini or OpenAI key, or
phrase by phrase to another key that can listen (Groq). Without any, a speech model on this PC writes it down if the user has
fetched it (voice_model.py), else Windows does, less well, in English. Nothing is saved.
"""
from __future__ import annotations

import array
import asyncio
import base64
import ctypes
import io
import json
import math
import re
import threading
import time
import wave
from ctypes import wintypes

import brains
import oai_tools
import pc_ears
import screen_plan
import voice_model

RATE, STEP = 16000, 800  # 50 ms a piece
PAUSE, NOTHING, MOST = 0.5, 7.0, 30.0  # seconds: quiet that ends a phrase, quiet at the start that gives up, the longest phrase
IDLE = 20.0  # seconds without a word after which it stops listening
AGAIN = 2.0  # seconds before a microphone that was lost is opened again
LONGEST = 20.0  # seconds of one phrase for the model on this PC: it reads all of it again and again
LIVE = {"gemini": "gemini-transcribe-live-1", "openai": "gpt-live-transcribe"}
NAMES = ["Glide", "Viola", "Chrome", "WhatsApp", "YouTube", "Gmail", "Notepad", "Calculator", "Downloads", "Excel", "Settings"]
QUIET = 110.0  # loudness (of 32768) that is never speech
BLOCKED = "Windows doesn't let me hear the microphone. Turn on Settings, Privacy & security, Microphone, Let desktop apps access your microphone."
NO_MIC = "I can't find a microphone on this PC."
USED_UP = "Your key's free limit is used up for now, so I missed that. Short commands still work, and I'm still listening."
LOST = "I couldn't write that down just now. Say it again, I'm still listening."
NO_WORDS = "I didn't hear anything. Press the microphone and say it again."
NO_EARS = "I can't hear yet. Add a free Gemini or Groq key in Viola, Settings, then press the microphone."


class _Format(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", wintypes.WORD), ("channels", wintypes.WORD), ("rate", wintypes.DWORD), ("bytes", wintypes.DWORD),
                ("align", wintypes.WORD), ("bits", wintypes.WORD), ("extra", wintypes.WORD)]


class _Header(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("size", wintypes.DWORD), ("got", wintypes.DWORD), ("user", ctypes.c_void_p),
                ("flags", wintypes.DWORD), ("loops", wintypes.DWORD), ("next", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]


class NoMicrophone(RuntimeError):
    """The microphone could not be opened."""


def microphone(over: threading.Event):
    """The sound of the default microphone, piece by piece, until `over` is set. Yields b"" when nothing came in time."""
    mm = ctypes.WinDLL("winmm")
    mm.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.UINT, ctypes.POINTER(_Format), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
    for name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
        getattr(mm, name).argtypes = [ctypes.c_void_p, ctypes.POINTER(_Header), wintypes.UINT]
    for name in ("waveInStart", "waveInReset", "waveInClose"):
        getattr(mm, name).argtypes = [ctypes.c_void_p]
    if not mm.waveInGetNumDevs():
        raise NoMicrophone(NO_MIC)
    line = ctypes.c_void_p()
    form = _Format(1, 1, RATE, RATE * 2, 2, 16, 0)
    if mm.waveInOpen(ctypes.byref(line), 0xFFFFFFFF, ctypes.byref(form), None, None, 0):
        raise NoMicrophone(BLOCKED)
    size, heads = ctypes.sizeof(_Header), []
    try:
        for _ in range(8):
            room = ctypes.create_string_buffer(STEP * 2)
            head = _Header(ctypes.cast(room, ctypes.c_void_p), STEP * 2)
            heads.append((head, room))
            mm.waveInPrepareHeader(line, ctypes.byref(head), size)
            mm.waveInAddBuffer(line, ctypes.byref(head), size)
        mm.waveInStart(line)
        i, since = 0, time.time()
        while not over.is_set():
            head, room = heads[i]
            if head.flags & 1:  # full
                data = room.raw[:head.got]
                mm.waveInAddBuffer(line, ctypes.byref(head), size)
                i, since = (i + 1) % len(heads), time.time()
                yield data
            elif time.time() - since > 1.5:
                since = time.time()
                yield b""
            else:
                time.sleep(0.01)
    finally:
        mm.waveInReset(line)
        for head, _room in heads:
            mm.waveInUnprepareHeader(line, ctypes.byref(head), size)
        mm.waveInClose(line)


def loudness(piece: bytes) -> float:
    """How loud a piece is (root mean square, 0 to 32768)."""
    a = array.array("h", piece)
    return math.sqrt(sum(v * v for v in a) / len(a)) if a else 0.0


class Ear:
    """Tells speech from the room, piece by piece, and keeps the sound of the phrase that is being said."""

    def __init__(self) -> None:
        self.seen: list[float] = []
        self.loud = 0.0
        self.reset()

    def reset(self) -> None:
        self.kept: list[bytes] = []
        self.spoke, self.quiet, self.first = 0, 0.0, 0

    def feed(self, piece: bytes) -> None:
        self.loud = loudness(piece)
        self.seen = (self.seen + [self.loud])[-60:]
        floor = sorted(self.seen)[len(self.seen) // 10]  # the room: the quietest tenth of the last three seconds
        self.kept.append(piece)
        if self.loud > max(QUIET, min(floor * 2.8, 2500.0)):
            if not self.spoke:
                self.kept = self.kept[-7:]  # a little of what came just before the first word
            self.spoke, self.quiet = self.spoke + 1, 0.0
        else:
            self.quiet += STEP / RATE

    @property
    def talking(self) -> bool:
        return self.spoke >= 4  # 0.2 s: more than a click of the mouse

    def sound(self) -> bytes:
        return b"".join(self.kept[:len(self.kept) - max(0, int(self.quiet * RATE / STEP) - 5)])


def louder(sound: bytes) -> bytes:
    """A quiet recording (the phone lies on the table) brought to a normal level; a loud one stays as it is."""
    a = array.array("h", sound[: len(sound) // 2 * 2])
    if not a:
        return sound
    top = sorted(map(abs, a[::7]))[int(len(a[::7]) * 0.995)]  # a click doesn't count
    by = min(20.0, 18000 / max(top, 1))
    return sound if by < 1.3 else array.array("h", (max(-32768, min(32767, int(x * by))) for x in a)).tobytes()


def as_wav(sound: bytes) -> bytes:
    """The recording as a WAV file in memory."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(sound)
    return out.getvalue()


# --- The live line: words come back while the user is still speaking ---

class _Line:
    """One WebSocket on its own asyncio thread. on_text(words so far, final) is called for the phrase being said."""

    def __init__(self, on_text) -> None:
        self.on_text, self.dead, self.ready = on_text, False, threading.Event()
        self.loop, self.out = asyncio.new_event_loop(), None
        threading.Thread(target=self._run, name="viola-live-ear", daemon=True).start()

    def _run(self) -> None:
        try:
            self.loop.run_until_complete(asyncio.wait_for(self._talk(), 600))
        except Exception as e:  # noqa: BLE001
            print(f"[hear] live line: {type(e).__name__} {str(e)[:100]}", flush=True)
        self.dead = True
        self.ready.set()

    async def _talk(self) -> None:
        from websockets.asyncio.client import connect

        self.out = asyncio.Queue()
        url, headers = self.where()
        async with connect(url, additional_headers=headers, open_timeout=6, max_size=None) as ws:
            await ws.send(json.dumps(self.hello()))

            async def send() -> None:
                while (m := await self.out.get()) is not None:
                    await ws.send(json.dumps(m))
                await ws.close()
            sender = asyncio.ensure_future(send())
            self.ready.set()
            try:
                async for raw in ws:
                    self.took(json.loads(raw))
            finally:
                sender.cancel()

    def _put(self, m) -> None:
        if self.ready.wait(6) and not self.dead:
            self.loop.call_soon_threadsafe(self.out.put_nowait, m)

    def close(self) -> None:
        threading.Thread(target=self._put, args=(None,), daemon=True).start()


class GeminiLine(_Line):
    """Gemini's live transcription (free and paid keys)."""

    def where(self) -> tuple[str, dict]:
        return ("wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent",
                {"x-goog-api-key": oai_tools.key("gemini")})

    def hello(self) -> dict:
        return {"setup": {"model": "models/" + LIVE["gemini"], "generationConfig": {"responseModalities": ["TEXT"]},
                          "inputAudioTranscription": {"languageCodes": [], "customVocabulary": NAMES}}}

    def send(self, piece: bytes) -> None:
        self._put({"realtimeInput": {"audio": {"data": base64.b64encode(piece).decode(), "mimeType": f"audio/pcm;rate={RATE}"}}})

    def end(self) -> None:
        self._put({"realtimeInput": {"audioStreamEnd": True}})

    def took(self, m: dict) -> None:
        said = m.get("serverContent") or {}
        for key, final in (("interimInputTranscription", False), ("inputTranscription", True)):
            if key in said:
                self.on_text(str((said[key] or {}).get("text") or ""), final)


class OpenAILine(_Line):
    """OpenAI's live transcription (needs credit)."""

    def __init__(self, on_text) -> None:
        self.parts: dict[str, str] = {}
        super().__init__(on_text)

    def where(self) -> tuple[str, dict]:
        return "wss://api.openai.com/v1/realtime?intent=transcription", {"Authorization": f"Bearer {oai_tools.key('openai')}"}

    def hello(self) -> dict:
        return {"type": "session.update", "session": {"type": "transcription", "audio": {"input": {
            "format": {"type": "audio/pcm", "rate": 24000}, "turn_detection": None,
            "transcription": {"model": LIVE["openai"], "delay": "minimal", "keywords": NAMES}}}}}

    def send(self, piece: bytes) -> None:
        a = array.array("h", piece)  # 16 kHz to 24 kHz: every second sample gets one in between
        out = array.array("h")
        for i in range(0, len(a) - 1, 2):
            out.extend((a[i], (a[i] + 2 * a[i + 1]) // 3, (2 * a[i + 1] + (a[i + 2] if i + 2 < len(a) else a[i + 1])) // 3))
        self._put({"type": "input_audio_buffer.append", "audio": base64.b64encode(out.tobytes()).decode()})

    def end(self) -> None:
        self._put({"type": "input_audio_buffer.commit"})

    def took(self, m: dict) -> None:
        kind, item = m.get("type") or "", str(m.get("item_id") or "")
        if kind.endswith("input_audio_transcription.delta"):
            self.parts[item] = self.parts.get(item, "") + str(m.get("delta") or "")
            self.on_text(self.parts[item], False)
        elif kind.endswith("input_audio_transcription.completed"):
            self.on_text(str(m.get("transcript") or ""), True)
        elif kind == "error":
            raise RuntimeError(str((m.get("error") or {}).get("code") or "error"))


def can() -> bool:
    """Is there anything that can listen: a key, or Windows itself?"""
    return bool(brains.ears() or voice_model.there() or pc_ears.program())


def line(on_text) -> _Line | None:
    """A live line for the user's keys, or None (then each phrase is written down when it is over)."""
    have = brains.tiers()
    if "gemini" in have or have.get("openai") == "paid":
        return GeminiLine(on_text) if "gemini" in have else OpenAILine(on_text)
    if not any(brains.wait_for(x) <= 0 for x in brains.ears()) and (model := voice_model.writer()):  # no key, or its limit is used up
        return voice_model.Line(on_text, model, list(pc_ears.names().values()))
    return None


# --- One press of the microphone ---

_OPEN_END = re.compile(r"(?:^|\s)(?:பண்\S*(?:ி|i)|pan+i|and|then|to|the|with|in|on|for|a|அப்புறம்|appuram)$|[,:-]$", re.I)


# Speech written down on this PC is everything said in the room. Only what is put like a command goes to Glide.
_LEAD = (r"(?:(?:please|now|then|and|so|ok|okay|hey|hi|just|also|next|no|viola|glide|(?:can|could|will|would) you|i (?:want|need) you to|"
         r"i'd like you to|let's|go ahead and),? )*")
_DOES = ("open|start|launch|close|quit|exit|switch|go|minimi[sz]e|maximi[sz]e|scroll|click|double click|right click|press|hit|tap|type|write|search|find|"
         "look up|show|hide|play|pause|resume|stop|cancel|continue|wait|undo|redo|save|export|render|import|add|put|place|insert|create|make|build|draw|"
         "design|cut|split|trim|crop|delete|remove|clear|copy|paste|move|drag|drop|select|pick|choose|set|turn|change|replace|rename|rotate|resize|scale|"
         "zoom|increase|decrease|raise|lower|brighten|darken|fade|apply|use|download|upload|install|send|reply|email|message|call|book|order|check|read|"
         "summari[sz]e|translate|tell me|remind|take a screenshot|fill|sort|format|convert|record|mute|unmute|refresh|reload|animate|colou?r|grade|fix|edit|"
         "speed up|slow down|bring|extend|shorten|connect|run|give it|keep")
_COMMAND = re.compile(rf"{_LEAD}(?:{_DOES})\b(?! (?:to be|ing)\b)|.*\b(?:pannu|panni|pannunga|podu|kaattu|open|close)[.!]?$"
                      r"|.*(?:பண்ணு|பண்ணுங்க|பண்ணி|போடு|போ|காட்டு|வை|எடு|மாத்து|நிறுத்து|நிப்பாட்டு|ஸ்டாப்|ப்ளே|பிளே|ஓபன்)[.!]?$", re.I)


def meant(text: str) -> bool:
    """Is this put like something to do, not talk in the room?"""
    text = text.strip()
    if any(_COMMAND.match(part) for part in re.split(r"(?<=[.!?])\s+", text)):  # "I like this. Can you put it on every clip?"
        return True
    return bool(screen_plan.instant(text) or text.lower().strip(" .!") in pc_ears.PHRASES)


def names_follow(text: str) -> bool:
    """"Close everything except Chrome": another name to keep may follow after a breath."""
    acts = screen_plan.instant(text)
    return bool(acts and acts[0].get("do") == "close_others" and not re.search(r"(?:close|quit|pannu\S*|podu|moodu|மூடு|பண்\S*)[.!]?$", text, re.I))


def over(text: str, quiet: float, still: float, own: bool = False) -> bool:
    """Is the sentence finished? quiet: seconds without speech; still: seconds since the words last changed; own: the words come
    from this PC, right behind the sound."""
    if _OPEN_END.search(text.strip(" .")):
        return quiet >= 1.6
    if names_follow(text):
        return quiet >= 1.4
    if own:
        return quiet >= (0.45 if screen_plan.instant(text) else 0.9)
    return quiet >= (0.3 if re.search(r"[.!?]$", text) else 0.75) and (still >= 0.3 or text[-1:] in ".!?")


class Take:
    """Listens until the user touches the bar. Each phrase goes to done(words, problem, more), which says whether to go on; the first
    part of a sentence that is still being said goes to early(part). stay: go on however long nobody speaks. pc: Windows' own
    ears; speaker: whether this PC plays sound, and then only clear commands count, not what a film says."""

    def __init__(self, bar, done, early=lambda part: None, source=microphone, live=line, stay=False, pc=lambda: None, speaker=None) -> None:
        self.bar, self.done, self.early, self.source, self.live = bar, done, early, source, live
        self.stay, self.make_pc, self.speaker, self.pc, self.own = stay, pc, speaker, None, False
        self.over, self.ended, self.dropped = threading.Event(), threading.Event(), False
        self.text, self.changed, self.stale, self.sent_part = "", 0.0, 0.0, ""
        self.revived, self.pause = 0.0, PAUSE
        self.told = (0.0, set())  # over a film: until when, and the words of the last command
        self.replaced = False
        self.told_him: set[str] = set()  # problems that were said already
        self.closing, self.waited = "", 0.0  # "close everything except ...", until it is sure that no other name follows
        threading.Thread(target=self._run, name="viola-hear", daemon=True).start()

    def stop(self) -> None:
        """The button again: what was said so far is the last phrase."""
        self.ended.set()

    def cancel(self, replaced: bool = False) -> None:
        """Forget what is being said. replaced: the next one listens already, so the bar hears nothing more from this one."""
        self.dropped, self.replaced = True, replaced
        self.ended.set()
        self.over.set()

    def _words(self, text: str, final: bool) -> None:
        if self.stale and time.time() < self.stale:  # still about the phrase that was sent already
            self.stale = 0.0 if final else self.stale
            return
        text = " ".join(text.split())
        if self._film():
            return
        if self.dropped or not text or text == self.text or final and len(text) < len(self.text) * 0.7:
            return
        self.text, self.changed = text, time.time()
        self.bar.words(text)
        self._start(text)

    def _start(self, text: str) -> None:
        """Do the first part of the sentence already, once."""
        if not self.sent_part and (part := screen_plan.first_part(text)):
            self.sent_part = part
            self.early(part)

    def _phrase(self, text: str, more: bool) -> bool:
        self.pause = PAUSE
        self.text, self.sent_part, self.stale = "", "", 0.0 if self.own else time.time() + 1.5
        if self.pc:
            self.pc.start = self.pc.command = ""  # they belong to this phrase, not to the next
        return self.done(text, "", more)

    def _tell(self, problem: str) -> None:
        """Say what is wrong once; it listens on."""
        if problem not in self.told_him and not self.dropped:
            self.told_him.add(problem)
            self.done("", problem, True)

    def _sound(self):
        """The microphone's sound. While Glide is on, one that is lost (headphones pulled out, the laptop slept) or can't be opened is
        opened again and again."""
        while True:
            try:
                for piece in self.source(self.over):
                    if not piece:
                        raise NoMicrophone(BLOCKED)
                    yield piece
                return
            except (NoMicrophone, OSError) as e:
                if not self.stay:
                    raise
                print(f"[hear] the microphone is gone: {type(e).__name__}", flush=True)
                self.bar.mic("ready")
                if str(e) == NO_MIC:
                    self._tell(NO_MIC)
                if self.over.wait(AGAIN) or self.ended.is_set():
                    return

    def _failed(self, e: Exception, ear: Ear):
        """One phrase couldn't be written down. The model on this PC takes over this very sound if it is there, else he is told."""
        print(f"[hear] a phrase was lost: {type(e).__name__}", flush=True)
        if ws := self._open(ear):
            return ws
        self._tell(USED_UP if isinstance(e, brains.Refused) and "429" in str(e) else LOST)
        return None

    def _open(self, ear: Ear):
        """The live line of the user's key, opened when somebody speaks, with what was said until now."""
        if ws := self.live(self._words):
            self.own = getattr(ws, "own", False)
            for piece in ear.kept:
                ws.send(piece)
        elif self.own:
            self._weaker()
        return ws

    def _run(self) -> None:
        ear, problem, heard, idle = Ear(), "", False, 0.0  # idle: seconds of sound without a word
        ws, told, seconds = None if self.stay else self.live(self._words), False, 0.0
        try:
            self.pc = self.make_pc()
            print("[hear] listening", flush=True)
            for piece in self._sound():
                ear.feed(piece)
                self.bar.mic("on", min(1.0, ear.loud / 3000.0) ** 0.6)
                if ws and self.own:
                    ws.talking = ear.talking
                if ws and not ws.dead:
                    ws.send(piece)
                elif self.stay and ear.talking and not ear.quiet and not self._film():
                    ws = self._open(ear)
                if self.pc and self.pc.dead and seconds - self.revived > 3.0:  # they stopped: new ones, half a second later
                    self.revived, self.pc = seconds, self.make_pc()
                if self.pc:
                    self.pc.send(piece)
                    if ear.talking and ear.quiet >= 0.15 and not told:
                        self.pc.send(b"", True)
                    told = ear.talking and ear.quiet >= 0.15
                ending, now = self.ended.is_set(), time.time()
                idle += STEP / RATE
                seconds += STEP / RATE
                if ws and self.stay and idle > 12.0:  # nobody speaks: nothing is sent anywhere
                    ws.close()
                    ws = None
                if ear.talking or self.text:
                    idle = 0.0
                    try:
                        text = self._finished(ear, ws, ending, now)
                    except Exception as e:  # noqa: BLE001
                        if not self.stay:
                            raise
                        if ws:
                            ws.close()
                        ws = self._failed(e, ear)
                        text = "" if ws else None
                    if text:
                        heard = True
                        if ws and not ws.dead:
                            ws.end()
                        ear.reset()
                        if not self._phrase(text, not ending) or ending:
                            break
                    elif text is None:  # a noise, no words
                        ear.reset()
                        self.text = self.sent_part = ""
                        if ws and self.own:
                            ws.end()
                        if self.pc:
                            self.pc.reset()
                if ending and not (ear.talking or self.text):
                    break
                if self.stay:
                    if seconds >= IDLE and not heard and not any(ear.seen):  # switched off, or a noise filter in a quiet room
                        self._tell(BLOCKED)
                    continue
                if idle > (IDLE if heard else NOTHING):
                    problem = "" if heard else BLOCKED if not any(ear.seen) else NO_WORDS
                    break
        except NoMicrophone as e:
            problem = str(e)
        except Exception as e:  # noqa: BLE001
            print(f"[hear] {type(e).__name__}: {str(e)[:120]}", flush=True)
            problem = "I couldn't write that down just now. Type it, or try again in a moment."
        self.over.set()
        for one in (ws, self.pc):
            if one:
                one.close()
        print(f"[hear] stopped: {'the user types' if self.dropped else 'a problem' if problem else 'over'}", flush=True)
        if problem and not self.dropped:
            self.done("", problem, False)
        if not self.replaced:
            self.bar.mic("ready")

    def _finished(self, ear: Ear, ws, ending: bool, now: float) -> str | None:
        """The phrase when it is complete, "" while it goes on, None when the sound had no words in it."""
        if self.pc and not self.pc.dead:
            if (text := self._pc(ear)) or not brains.ears() and not (ws and not ws.dead):
                return text
            if self._film():
                return self._over_film(ear)
        if ws and not ws.dead:
            if self.own:
                return self._own(ear, ending)
            if self.text and (over(self.text, ear.quiet, now - self.changed) or ending and (ear.quiet > 0.5 or now - self.changed > 0.6)):
                return self.text
            if self.text or ear.quiet < 2.0 and not (ending and ear.quiet > 1.2):
                return ""
        elif ear.quiet < self.pause and not ending and len(ear.kept) * STEP / RATE < MOST:
            return ""
        if not brains.ears() and (self.pc or self.own):
            return None
        t = time.time()  # no live line, or it said nothing: the whole phrase at once
        words = brains.hear(as_wav(ear.sound()))
        print(f"[hear] a phrase written down in {time.time() - t:.2f}s", flush=True)
        if words and self.pause == PAUSE and not ending and names_follow(words):
            self.pause = 1.4  # then the whole is written down once more
            return ""
        return words or None

    def _over_film(self, ear: Ear) -> str | None:
        """Something short was said while this PC plays sound: the user over the video, or the video itself. Only what is put like a
        command goes on, and there the model still judges it."""
        if ear.quiet < PAUSE:
            return ""
        if not brains.ears() or not 0.3 <= len(ear.kept) * STEP / RATE - ear.quiet <= 6.0:
            return None
        try:
            words = brains.hear(as_wav(ear.sound()))
        except brains.Refused:
            return None  # the free limit: the short commands still work
        if len(words.split()) > 14 or not meant(words):
            return None
        self.told = (time.time() + 3.0, set(re.findall(r"\w+", words.lower())))
        return words

    def _again(self, command: str) -> bool:
        """Windows brings, a moment later, the command that the key wrote down already."""
        until, words = self.told
        mine = re.findall(r"\w+", command.lower())
        return time.time() < until and 2 * sum(w in words for w in mine) >= len(mine)

    def _closing(self, command: str, ear: Ear) -> str:
        """A command that closes something is only taken when nothing speaks against it: "close everything except Chrome" was heard
        as "close Chrome", and after "except Chrome" a second name may follow."""
        many = re.compile(r"\b(?:except|everything|all|but)\b", re.I)
        if not many.search(command):
            return "" if many.search(self.text) else command
        if brains.ears() or self.own:
            return ""  # the better listener has the whole sentence
        if self.waited and ear.quiet < self.waited:  # he went on speaking: which names, nobody knows for sure
            self.bar.missed(command + " ...")
            self.closing = ""
            self.waited = 0.0
            return ""
        self.waited = 0.0 if ear.quiet >= 1.4 else ear.quiet
        self.closing = "" if ear.quiet >= 1.4 else command
        return command if ear.quiet >= 1.4 else ""

    def _own(self, ear: Ear, ending: bool) -> str | None:
        """The phrase from the model on this PC: only when it is put like a command. A cough becomes "Okay" there."""
        seconds = len(ear.kept) * STEP / RATE
        if not self.text:
            return None if ear.quiet > 1.5 or seconds > 6 or ending and ear.quiet > 0.8 else ""
        if not (over(self.text, ear.quiet, 0.0, True) or seconds > LONGEST or ending and ear.quiet > 0.5):
            return ""
        if meant(self.text):
            return self.text
        if 3 <= len(self.text.split()) <= 14:
            self.bar.missed(self.text)
        return None

    def _weaker(self) -> None:
        """The model on this PC doesn't run any more: Windows listens for whole sentences as well as it can."""
        self.own = False
        if self.pc:
            self.pc.close()
        self.pc = self.make_pc()
        self.bar.words("The speech model stopped. Short commands still work.")

    def _film(self) -> bool:
        return bool(self.speaker and self.speaker.playing)

    def _pc(self, ear: Ear) -> str | None:
        """What Windows heard: a clear command at once; free speech only when nothing better can listen."""
        pc = self.pc
        if pc.start:
            self._start(pc.start)
        pc.command = pc.command or self.closing
        if pc.command and self._film() and (pc.sure < pc_ears.SURE or self._again(pc.command)):
            pc.reset()  # a voice in the film that sounds a little like a command
        if pc.command.lower().startswith("close "):
            pc.command = self._closing(pc.command, ear)
        if pc.command and ear.quiet >= 0.2 and len(self.text.split()) <= len(pc.command.split()) + 1:
            text = pc.command
            pc.took()
            return text
        if brains.ears() or self.own or ear.quiet < 1.2:
            return ""
        if not (pc.free or pc.unsure) and ear.quiet < 2.8:
            return ""  # Windows still thinks
        text, unsure, film = pc.words(), pc.unsure, self._film()
        pc.reset()
        if film:
            return None
        if unsure and (not text or " and " not in text) and 1 < len(unsure.split()) <= 14:  # nothing, or only the start, was clear
            self.bar.missed(unsure)
        if text and not meant(text):
            self.bar.missed(text)
            return None
        return text or None
