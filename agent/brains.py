"""One way to ask any model, whatever the user has: a ChatGPT plan, or a key for OpenAI, Anthropic, Gemini, OpenRouter, Groq; Ollama, or a server of the user's own.

Two tiers per provider:
    fast   plain steps. Small, quick, cheap; answers without thinking first.
    smart  steps that need more: the first look at a big task, a step that failed, an app with nothing readable.

Every call is plain HTTPS on one kept-open connection (no provider SDK). Two things keep it working without an update:
- a parameter the model doesn't take is dropped and the call repeated (the provider names it in its error);
- a model that was shut down is replaced by the newest one of the same kind from the provider's own model list.

Settings: VIOLA_SCREEN_MODELS / VIOLA_SMART_MODELS ("provider:model, ...") put the user's own choice first.
keys.json next to this file holds what setup found out about each key (free or paid), never the key itself.
"""
from __future__ import annotations

import base64
import json
import os
import re
import queue
import threading
import time
from pathlib import Path

import chatgpt_plan
import oai_tools
import own_server
import paths

STATE = Path(os.getenv("VIOLA_KEYS_FILE") or paths.data("keys.json"))

# provider -> tier -> models in order. "blind" ones can't be shown a picture.
MODELS = {
    "chatgpt": {"fast": ["gpt-6-luna", "gpt-5.6-luna"], "smart": ["gpt-6.2-sol", "gpt-6.1-terra"]},  # the user's ChatGPT plan, no key
    "openai": {"fast": ["gpt-6-luna", "gpt-5.6-luna", "gpt-5.4-mini"], "smart": ["gpt-6.1-terra", "gpt-5.6-terra"]},
    "anthropic": {"fast": ["claude-haiku-5-5"], "smart": ["claude-sonnet-5-6", "claude-sonnet-5-5"]},
    "gemini": {"fast": ["gemini-3.5-flash-lite", "gemini-flash-lite-latest"],
               "smart": ["gemini-3-flash-preview", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-flash-latest"]},
    "openrouter": {"fast": ["openai/gpt-6-luna", "anthropic/claude-haiku-5.5", "google/gemini-3.5-flash-lite"],
                   "smart": ["openai/gpt-6.1-terra", "anthropic/claude-sonnet-5.6", "google/gemini-3.8-flash"]},
    "groq": {"fast": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"], "smart": ["qwen/qwen3.8-27b"]},
    "ollama": {"fast": [], "smart": []},  # whatever is installed, see _ollama()
    "server": {"fast": [], "smart": []},  # the user's own address, see own_server.py
}
# A paid Gemini key: Helium answers without thinking first like the small one and aims better; its free servers are too busy.
GEMINI_PAID = {"fast": ["gemini-helium", "gemini-3.5-flash-lite"], "smart": ["gemini-3.8-flash", "gemini-4-hydrogen", "gemini-3.6-flash"]}
OPENROUTER_FREE = {"fast": ["google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free", "openrouter/free"],
                   "smart": ["nvidia/nemotron-3.5-super-vl:free", "google/gemma-4-31b-it:free"]}
# On a paid Gemini key the bigger model has real limits, so it can take the hard steps straight away.
ORDER_PAID = ["chatgpt", "openai", "anthropic", "gemini", "openrouter", "groq", "server"]
ORDER_FREE = ["gemini", "groq", "openrouter", "server", "ollama"]
BLIND = re.compile(r"gpt-oss|deepseek|llama-3\.[13]|codex", re.I)
KIND = {"fast": re.compile(r"luna|nano|(?<!ge)mini|haiku|lite|helium", re.I), "smart": re.compile(r"terra|\bsol\b|sonnet|flash(?!.*lite)", re.I)}

_http = None
_lock = threading.Lock()
_cool: dict[str, float] = {}
_drop: dict[str, set] = {}  # spec -> parameters that model refused
_instead: dict[str, str] = {}  # a model that is gone -> the one used in its place
_listed: dict[str, list[str]] = {}
_mtime, _tiers = 0.0, {}


class Refused(RuntimeError):
    """The provider answered with an error."""


def client():
    global _http
    import httpx

    with _lock:
        if _http is None:
            _http = httpx.Client(timeout=30, limits=httpx.Limits(keepalive_expiry=300, max_connections=20))
    return _http


# --- What the user has ---------------------------------------------------------------------------

def tiers() -> dict[str, str]:
    """provider -> "paid" or "free", for every provider with a key that works."""
    global _mtime, _tiers
    try:
        at = STATE.stat().st_mtime
        if at != _mtime:
            _mtime, _tiers = at, json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _tiers = {}
    out = {}
    for p in MODELS:
        known = _tiers.get(p, "")
        if p == "ollama":
            if known == "local":
                out[p] = "local"
        elif p == "server":
            if own_server.models():
                out[p] = "local" if own_server.here(own_server.base()) else "paid" if own_server.sees() else "free"  # paid: a picture with every step
        elif p == "chatgpt":
            if chatgpt_plan.signed_in():
                out[p] = "paid"
        elif oai_tools.key(p) and known not in ("invalid", "no_credit"):
            out[p] = known if known in ("free", "paid") else "paid" if p in ("openai", "anthropic") else "free"
    return out


def save_tiers(found: dict[str, str]) -> None:
    """Remember what the key check said, so nothing has to be asked again at every start."""
    tmp = STATE.with_suffix(".new")
    tmp.write_text(json.dumps(found), encoding="utf-8")
    os.replace(tmp, STATE)


NEEDED = ("gemini", "groq")  # Viola's base, one of them is enough: it listens, in any language, and does the everyday tasks


def missing() -> list[str]:
    """The keys to choose one from while there is none of them; [] when Glide can start. One that only rests at its limit counts."""
    have = tiers()
    return [] if any(p in have for p in NEEDED) else list(NEEDED)


def paid() -> bool:
    return "paid" in tiers().values()


def rich(big: bool = True) -> bool:
    """Does a paid model take the next step of such a task? Only then every step gets a picture and the whole screen's text."""
    first = next((x for x in chain("fast", big) if not wait_for(x)), "")
    return tiers().get(first.partition(":")[0]) == "paid"


def _mine(env: str) -> list[str]:
    have = tiers()
    return [x.strip() for x in oai_tools.key_from_env(env).split(",") if x.strip().split(":", 1)[0] in have]


def _ollama() -> list[str]:
    if "ollama" not in _listed:
        try:
            tags = client().get("http://127.0.0.1:11434/api/tags", timeout=2).json().get("models") or []
            names = [m["name"] for m in tags]
        except Exception:  # noqa: BLE001
            names = []
        sees = re.compile(r"llava|vision|-vl|gemma3|gemma-?4|qwen.*vl|minicpm-v|moondream", re.I)
        _listed["ollama"] = sorted(names, key=lambda n: not sees.search(n))
    return _listed["ollama"]


def chain(tier: str, big: bool = True) -> list[str]:
    """The models to try for a tier, best first: the user's own choice, paid ones, then free ones. An everyday task (not big)
    goes to Gemini and Groq first; what else is connected (ChatGPT, a paid key) then only helps out."""
    have = tiers()
    out = _mine("VIOLA_SCREEN_MODELS" if tier == "fast" else "VIOLA_SMART_MODELS")
    if os.getenv("VIOLA_BIG") == "claude":
        have.pop("chatgpt", None)  # his choice in Settings: big tasks are given in the Claude app, so the ChatGPT plan rests
    ranked = [p for p in ORDER_PAID if have.get(p) == "paid"] + [p for p in ORDER_FREE if have.get(p) in ("free", "local")]
    if not big:
        ranked.sort(key=lambda p: p not in NEEDED)
    for p in ranked:
        names = OPENROUTER_FREE[tier] if p == "openrouter" and have[p] == "free" else _ollama() if p == "ollama" else own_server.models() if p == "server" \
            else GEMINI_PAID[tier] if p == "gemini" and have[p] == "paid" else MODELS[p][tier]
        out += [f"{p}:{m}" for m in names]
    return list(dict.fromkeys(out))


def sees(spec: str) -> bool:
    if spec.startswith("server:"):
        return own_server.sees()  # it was tried with a picture when it was added
    return not BLIND.search(spec)


def grid(spec: str) -> bool:
    """Does this model point on a 0-1000 grid over the picture, whatever it is told? (measured 22 Dec 2026: Gemini and Qwen are
    2-9 px off when read that way and about 370 px off when read as pixels)"""
    return bool(re.search(r"gemini|gemma|qwen", _instead.get(spec, spec) + spec, re.I))


def size_of(shot: str) -> tuple[int, int]:
    """Width and height of a base64 picture."""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(base64.b64decode(shot))) as img:
        return img.size


def wait_for(spec: str) -> float:
    """Seconds until this model may be asked again (0 = now)."""
    return max(0.0, _cool.get(spec, 0) - time.time())


_took: dict[str, float] = {}  # model -> seconds until its answer began, lately


def pace(spec: str) -> float:
    """How long this model takes to start answering just now: what was measured, else what is usual. The user's own choice
    comes before everything, and the smallest model counts as slower than it is: it only helps out when the others can't."""
    if spec in _mine("VIOLA_SCREEN_MODELS"):
        return 0.0
    usual = {"groq": 0.7, "ollama": 9.0, "server": 6.0}.get(spec.partition(":")[0], 2.0)
    return _took.get(spec, usual) + (1.0 if "gpt-oss-20b" in spec else 0.0)


def _note_pace(spec: str, seconds: float) -> None:
    _took[spec] = seconds if spec not in _took else _took[spec] * 0.6 + seconds * 0.4


# --- Asking --------------------------------------------------------------------------------------

def _body(provider: str, model: str, system: str, user: str, shots: list[str], as_json: bool, smart: bool,
          most: int) -> tuple[str, dict, dict]:
    """(url, headers, body) in the provider's own format."""
    key = "ollama" if provider == "ollama" else own_server.key() or "none" if provider == "server" else chatgpt_plan.token() if provider == "chatgpt" else oai_tools.key(provider)
    if provider == "chatgpt":
        return f"{chatgpt_plan.API}/responses", {"Authorization": f"Bearer {key}"}, chatgpt_plan.body(model, system, user, shots, as_json, smart)
    if provider == "gemini":
        parts = [{"inlineData": {"mimeType": "image/jpeg", "data": s}} for s in shots] + [{"text": user}]
        quick = not smart and re.search(r"lite|helium", model)  # the others refuse "minimal"
        config: dict = {"maxOutputTokens": most, "thinkingConfig": {"thinkingLevel": "minimal" if quick else "low"}}
        if as_json:
            config["responseMimeType"] = "application/json"
        if shots:  # low = 264 tokens a picture instead of 1,100, and it read 96 of 96 small labels (21 Dec test)
            config["mediaResolution"] = "MEDIA_RESOLUTION_LOW"
        return (f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {"x-goog-api-key": key},
                {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": parts}],
                 "generationConfig": config, **({"serviceTier": "priority"} if tiers().get("gemini") == "paid" else {})})
    if provider == "anthropic":
        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": s}} for s in shots]
        body = {"model": model, "max_tokens": most + (2000 if smart else 0),
                "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                "messages": [{"role": "user", "content": [*content, {"type": "text", "text": user}]}],
                "output_config": {"effort": "low"}}
        if not smart:
            body["thinking"] = {"type": "disabled"}
        return "https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, body
    base = "http://127.0.0.1:11434/v1" if provider == "ollama" else own_server.base() if provider == "server" else oai_tools.PROVIDERS[provider][1]
    content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + s}} for s in shots]
    body = {"model": model, "messages": [{"role": "system", "content": system},
                                         {"role": "user", "content": [*content, {"type": "text", "text": user}] if shots else user}]}
    if as_json:
        body["response_format"] = {"type": "json_object"}
    if provider == "openai":
        body["reasoning_effort"] = "low" if smart else "none"
        body["service_tier"] = "fast"  # answers start sooner; twice the (small) price of the plain tier
        body["max_completion_tokens"] = most + (2000 if smart else 0)
    elif provider == "openrouter":
        body["reasoning"] = {"effort": "low"} if smart else {"enabled": False}
        body["max_tokens"] = most + (2000 if smart else 0)
    elif "gpt-oss" in model:
        body["reasoning_effort"] = "low"
    return f"{base}/chat/completions", {"Authorization": f"Bearer {key}"}, body


def _said(provider: str, data: dict) -> str:
    if provider == "gemini":
        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if provider == "anthropic":
        return "".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text")
    return ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


# A refused parameter: its name in the provider's words -> where it is in our body.
_OPTIONAL = {"reasoning_effort": "reasoning_effort", "reasoning": "reasoning", "thinking": "thinking", "effort": "output_config",
             "output_config": "output_config", "response_format": "response_format", "max_completion_tokens": "max_completion_tokens",
             "json": "response_format", "text.format": "text", "thinkingconfig": "thinkingConfig", "thinking_level": "thinkingConfig",
             "thinking level": "thinkingConfig", "thinkinglevel": "thinkingConfig", "media_resolution": "mediaResolution",
             "mediaresolution": "mediaResolution", "media resolution": "mediaResolution", "cache_control": "cache_control",
             "service_tier": "service_tier", "service tier": "service_tier", "servicetier": "serviceTier"}


def _without(body: dict, names: set) -> dict:
    body = {k: v for k, v in body.items() if k not in names}
    if "generationConfig" in body:
        body["generationConfig"] = {k: v for k, v in body["generationConfig"].items() if k not in names}
    return body


def _fits(error: str, body: dict, dropped: set) -> str | None:
    """The optional parameter this 400 complains about, if it is one we sent."""
    low = error.lower()
    inside = {*body, *body.get("generationConfig", {})}
    return next((where for word, where in sorted(_OPTIONAL.items(), key=lambda x: -len(x[0]))
                 if word in low and where in inside and where not in dropped), None)


def models_of(provider: str) -> list[str]:
    """The provider's own list of models, newest first where it says so."""
    if provider in ("ollama", "server"):
        return _ollama() if provider == "ollama" else own_server.models()
    if provider == "chatgpt" and provider not in _listed:
        try:
            _listed[provider] = chatgpt_plan.models()
        except Exception:  # noqa: BLE001
            return []
    if provider not in _listed:
        key = oai_tools.key(provider)
        try:
            if provider == "gemini":
                r = client().get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", headers={"x-goog-api-key": key}, timeout=8)
                rows = [(0, m["name"].split("/", 1)[1]) for m in r.json().get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
            elif provider == "anthropic":
                r = client().get("https://api.anthropic.com/v1/models?limit=100", headers={"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout=8)
                rows = [(m.get("created_at", ""), m["id"]) for m in r.json().get("data", [])]
            else:
                r = client().get(f"{oai_tools.PROVIDERS[provider][1]}/models", headers={"Authorization": f"Bearer {key}"}, timeout=8)
                rows = [(m.get("created") or 0, m["id"]) for m in r.json().get("data", [])]
            _listed[provider] = [name for _at, name in sorted(rows, key=lambda x: str(x[0]).zfill(12), reverse=True)]
        except Exception:  # noqa: BLE001
            return []
    return _listed[provider]


_NOT_CHAT = re.compile(r"audio|tts|transcribe|realtime|image|embed|search|live|moderation|codex|instruct|batch|guard|whisper|robotics|computer-use", re.I)


def _replacement(provider: str, model: str, smart: bool) -> str | None:
    """A model of the same kind that still exists, from the provider's list."""
    names = [n for n in models_of(provider) if not _NOT_CHAT.search(n) and n != model]
    known = [m for m in MODELS[provider]["smart" if smart else "fast"] if m in names]
    return next(iter(known + [n for n in names if KIND["smart" if smart else "fast"].search(n)]), None)


def _pause(spec: str, error: str) -> float:
    """How long to leave a model alone after an error; returns the seconds."""
    error = re.sub(r"https?://\S+", "", error)  # Groq ends every limit message with a link to its billing page
    m = re.search(r"try again in (?:(\d+)m)?(\d+(?:\.\d+)?)(ms|s)|retry(?:Delay)?\W+(\d+(?:\.\d+)?)s?", error, re.I)
    code = error[:3]
    if m and m[2]:
        secs = int(m[1] or 0) * 60 + float(m[2]) / (1000 if m[3] == "ms" else 1)
    elif m and m[4]:
        secs = float(m[4])
    else:
        secs = 600.0 if code in ("400", "401", "402", "403", "404") else 30.0 if code in ("429", "413") else 20.0
    if "subscription_sharing_usage_limit" in error:  # when it ends isn't said: look again in a quarter of an hour
        secs = 900.0
    if code == "429" and re.search(r"per ?day|\bTPD\b|\bRPD\b|insufficient_quota|credit_balance|billing", error, re.I):
        secs = secs if m else 3600.0  # it says itself when the next one is free
    _cool[spec] = time.time() + min(secs, 6 * 3600) + 0.2
    return secs


def ask(spec: str, system: str, user: str, shots: list[str] = (), as_json: bool = True, smart: bool = False,
        timeout: float = 12.0, most: int = 900, feed=None) -> str:
    """One answer from one model. Raises Refused with the provider's words; the model then rests for as long as it asked.
    feed(text so far) is called while the answer is being written; when it returns True the rest isn't waited for."""
    provider, _, model = spec.partition(":")
    model = _instead.get(spec, model)
    if tiers().get(provider) == "local":  # a model on this PC may take long to begin: it isn't broken because of that
        timeout = max(timeout, 45.0)
    if provider == "chatgpt":  # this route only streams
        feed = feed or (lambda text: False)
    renewed = False
    for _ in range(5):
        url, headers, body = _body(provider, model, system, user, list(shots), as_json, smart, most)
        dropped = _drop.setdefault(f"{provider}:{model}", set())
        try:
            if feed:
                began = time.time()

                def fed(text, first=[True]) -> bool:  # noqa: B006
                    if first and first.pop():
                        _note_pace(spec, time.time() - began)
                    return feed(text)
                r, said = _streamed(provider, url, headers, _without(body, dropped), timeout, fed)
                if said is not None:
                    return said
            else:
                r = client().post(url, headers=headers, json=_without(body, dropped), timeout=timeout)
        except chatgpt_plan.PlanError as e:  # the plan's limit can show up after the answer has begun
            _pause(spec, str(e))
            raise Refused(str(e)) from e
        except Exception as e:  # noqa: BLE001
            # Too slow is a busy model: leave it for a while. A lost connection may be back in a moment.
            _cool[spec] = time.time() + (120.0 if "Timeout" in type(e).__name__ and "Connect" not in type(e).__name__ else 4.0)
            if feed and "Timeout" in type(e).__name__:
                _note_pace(spec, timeout)
            raise Refused(f"{type(e).__name__}") from e
        if r.status_code == 200:
            return _said(provider, r.json())
        error = f"{r.status_code} {r.text[:1200]}"
        if provider == "chatgpt" and r.status_code == 401 and not renewed and chatgpt_plan.token(fresh=True):
            renewed = True
            continue
        if r.status_code == 400 and (part := _fits(error, body, dropped)):
            dropped.add(part)
            continue
        gone = r.status_code == 404 or (r.status_code == 400 and re.search(r"model.{0,60}(not exist|not found|deprecat|decommission|retired|shut)", error, re.I))
        if gone and (other := _replacement(provider, model, smart)) and _instead.get(spec) != other:
            print(f"[brains] {spec} is gone, using {other}", flush=True)
            _instead[spec] = model = other
            continue
        _pause(spec, error)
        raise Refused(re.sub(r"\s+", " ", error)[:400])
    raise Refused("the model refused every form of the request")


def _streamed(provider: str, url: str, headers: dict, body: dict, timeout: float, feed):
    """(response, None) for an error; (response, the text) once the answer is there or feed has had enough."""
    if provider == "gemini":
        url = url.replace(":generateContent", ":streamGenerateContent?alt=sse")
    else:
        body = {**body, "stream": True}
    text = ""
    with client().stream("POST", url, headers=headers, json=body, timeout=timeout) as r:
        if r.status_code != 200:
            r.read()
            return r, None
        for line in r.iter_lines():
            if not line.startswith("data:") or line[5:].strip() in ("", "[DONE]"):
                continue
            d = json.loads(line[5:])
            if provider == "chatgpt":
                text += (new := chatgpt_plan.piece(d))
                if d.get("type") == "response.completed" or new and feed(text):
                    return r, text
                continue
            if d.get("error") or d.get("type") == "error":
                if text:
                    break
                raise Refused(str(d.get("error"))[:300])
            if provider == "gemini":
                new = _said(provider, d)
            elif provider == "anthropic":
                new = (d.get("delta") or {}).get("text") or "" if d.get("type") == "content_block_delta" else ""
            else:
                new = (((d.get("choices") or [{}])[0]).get("delta") or {}).get("content") or ""
            if new:
                text += new
                if feed(text):
                    break
    if provider == "chatgpt":
        raise chatgpt_plan.PlanError("503 the answer was cut off")
    return r, text


def race(specs: list, call, late: float = 3.5, most: int = 3, drop=None):
    """The first good answer. One model is asked; when it is late, the next one is asked as well, and so on (up to `most` at
    once), so a busy model never holds up a step. When one fails, the next starts at once. call(spec) returns the answer or
    raises. Raises the last error when none answered. drop(answer) gets the good answers that came too late."""
    got, left, running, last, over = queue.Queue(), list(specs), 0, None, threading.Event()

    def one(spec):
        try:
            answer = call(spec)
            if over.is_set() and drop:
                drop(answer)
            got.put((answer, None))
        except Exception as e:  # noqa: BLE001
            got.put((None, e))

    while left or running:
        if left and running < most:
            threading.Thread(target=one, args=(left.pop(0),), daemon=True).start()
            running += 1
        try:
            answer, error = got.get(timeout=late if left and running < most else 60.0)
        except queue.Empty:
            if not left or running >= most:
                break
            continue
        running -= 1
        if error is None:
            over.set()
            return answer
        last = error
    raise last or Refused("no key that works")


def ask_any(specs: list[str], system: str, user: str, shots: list[str] = (), as_json: bool = True, smart: bool = False,
            timeout: float = 12.0, most: int = 900, log=print) -> tuple[str, str]:
    """(answer, model) from the first model that answers."""
    last = "no key that works"
    for spec in specs:
        if wait_for(spec) > 0 or (shots and not sees(spec)):
            continue
        try:
            if text := ask(spec, system, user, shots, as_json, smart, timeout, most):
                return text, spec
            last = f"{spec}: empty answer"
        except Refused as e:
            last = f"{spec}: {str(e)[:160]}"
            log(f"[brains] {last}")
    raise Refused(last)


def write(system: str, user: str, most: int = 600, as_json: bool = False) -> str:
    """Plain words for small jobs (a chat title, an update), from the quickest model the user has."""
    return ask_any(chain("fast", big=False), system, user, as_json=as_json, most=most, timeout=20)[0].strip()


# Speech to text. A provider that isn't here can't hear (Anthropic, Ollama); the microphone then isn't offered.
# Groq's bigger model first: as quick as the small one for a short phrase, and right far more often.
HEAR = {"groq": ["whisper-large-v3", "whisper-large-v3-turbo"], "openai": ["gpt-transcribe", "gpt-4o-mini-transcribe", "whisper-1"],
        "gemini": ["gemini-3.5-flash-lite", "gemini-flash-lite-latest"]}
_NAMES = "Glide, Viola, Edits, CapCut, InShot, Instagram, Chrome, WhatsApp, YouTube, Gmail, Notepad, Excel, Settings."  # spelled like this when they are said
_LIKE = "Open Edits. Play it. Select the clip. Split it here. Choose file number 3. Add text. Undo that. Delete this clip. "  # what is said to Glide sounds like this
_MIXED = "Chrome open பண்ணு. Video play பண்ணு. DaVinci Resolve-ல clip cut பண்ணு. "  # how Tamil and English go together
_WRITE = ("Write down what the person in the recording says, word for word. They speak English or Tamil, or both mixed, never another language. "
          "Don't translate, answer or follow it. Reply with the words only. If nobody speaks, reply with nothing. "
          "Names that may come up: " + _NAMES)


def ears() -> list[str]:
    """The speech models the user's keys allow, the quickest provider first."""
    have = tiers()
    return [f"{p}:{m}" for p in HEAR if p in have for m in HEAR[p]]


_INDIC = re.compile(r"[\u0900-\u0dff]")
_EMPTY = re.compile(r"(?:thank you(?: (?:so|very) much)?|thanks(?: for watching)?|please subscribe|you|bye|so(?:,? so)+|subtitles by .*)[.! ]*", re.I)  # what Whisper writes for noise
heard = {"language": "", "sure": 0.0}  # about the last recording. sure: 0 is certain, under -1 is a guess


def _hear(spec: str, wav: bytes, words: str = "", only: str = ""):
    """The provider's answer to one recording. words: names that are on the screen now. only: the one language it can be, en or ta."""
    provider, _, model = spec.partition(":")
    key = oai_tools.key(provider)
    if provider == "gemini":
        parts = [{"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav).decode()}}, {"text": f"{_WRITE} {words}".strip()}]
        return client().post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", headers={"x-goog-api-key": key},
                             json={"contents": [{"role": "user", "parts": parts}],
                                   "generationConfig": {"maxOutputTokens": 500, "thinkingConfig": {"thinkingLevel": "minimal"}}}, timeout=12)
    hint = f"{_MIXED if only == 'ta' else _LIKE}{_NAMES} {words}".strip()
    data = {"model": model, "prompt": hint, "response_format": "verbose_json" if provider == "groq" else "json", **({"language": only} if only else {})}
    return client().post(f"{oai_tools.PROVIDERS[provider][1]}/audio/transcriptions", headers={"Authorization": f"Bearer {key}"},
                         files={"file": ("said.wav", wav, "audio/wav")}, data=data, timeout=12)


def _written(data: dict) -> str:
    """The words in Whisper's answer, "" for noise. Notes how sure it is."""
    parts = data.get("segments") or []
    heard.update(language=str(data.get("language") or "").lower(), sure=sum(p.get("avg_logprob", 0) for p in parts) / len(parts) if parts else 0.0)
    if parts and all(p.get("no_speech_prob", 0) > 0.6 and p.get("avg_logprob", 0) < -0.7 for p in parts):
        return ""  # Whisper makes words up out of noise; it says so itself in these two numbers
    said = re.sub(r"^(.{4,}?[.!?]?)\s+\1$", r"\1", " ".join(str(data.get("text") or "").split()))  # it sometimes writes a short phrase twice
    return "" if _EMPTY.fullmatch(said) or not re.search(r"\w", said) else said


def _which(said: str) -> str:
    """English and Tamil are all that is spoken to Glide. The one to write it down again in, "" when it is fine as it is."""
    language = heard["language"]
    if _INDIC.search(said) or language == "tamil":
        return "ta"  # also "Hindi": that is how Tamil is often taken
    plain = said.isascii() and heard["sure"] > -0.5  # good English under a wrong label
    return "" if language in ("", "english") and said.isascii() or plain else "en"


def spoken(text: str) -> str:
    """The words without the times a model writes beside them ("00:00"); "" when nothing else is left."""
    text = " ".join(str(text or "").split())
    text = re.sub(r"^(?:[\[(]?\d{2}:\d{2}(?:[:.]\d{2,3})?[\])]?(?:\s*(?:-->|-)\s*)?)+(?=\s|$)", "", text).strip()
    return text if re.search(r"\w", text) else ""


def hear(wav: bytes, words: str = "") -> str:
    """The words in a recording, "" when nobody speaks. Raises Refused when no provider could listen.
    words: the names on the screen, so that "Captions" isn't heard as something else."""
    ready = [s for s in ears() if wait_for(s) <= 0]
    last = "no key that can listen" if not ears() else f"{ears()[0].partition(':')[0]}: 429 the limit is used up"
    heard.update(language="", sure=0.0)
    for spec in ready:
        try:
            r = _hear(spec, wav, words)
        except Exception as e:  # noqa: BLE001
            last = f"{spec.partition(':')[0]}: {type(e).__name__}"
            continue
        if r.status_code != 200:
            why = f"{r.status_code} {r.text[:600]}"
            _pause(spec, why)
            last = f"{spec.partition(':')[0]}: {why}"
            continue
        if spec.startswith("gemini"):
            return spoken(_said("gemini", r.json()))
        said = _written(r.json())
        if said and spec.startswith("groq") and (only := _which(said)):
            r = _hear(spec, wav, words, only)
            said = _written(r.json()) if r.status_code == 200 else said if only == "ta" else ""
        read_back = said.count(",") > 1 and said.strip(" .") in f"{_LIKE}{_NAMES} {words}"  # noise: the hint itself
        return "" if read_back or heard["sure"] < -1.0 else spoken(said)
    raise Refused(last)


def warm() -> None:
    """Open the connection to every provider the user has before the first task, so its first step isn't slower."""
    def one(provider: str) -> None:
        try:
            client().get(_body(provider, "x", "", "", [], False, False, 1)[0].rsplit("/", 1)[0], timeout=4)
        except Exception:  # noqa: BLE001
            pass
    for provider in dict.fromkeys(x.partition(":")[0] for x in chain("fast")):
        if provider != "ollama":
            threading.Thread(target=one, args=(provider,), daemon=True).start()


def picture(img) -> str:
    """A PIL image as the base64 JPEG the models get."""
    import io

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=70)
    return base64.b64encode(buf.getvalue()).decode("ascii")
