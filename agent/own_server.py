"""The user's own AI server: any address that speaks the OpenAI chat format (LM Studio, llama.cpp and vLLM on this PC; DeepSeek, Vercel's
gateway, a company's server on the internet).

It is set by pasting its address where a key goes, with its key and a model behind it when they are needed:
    http://localhost:1234/v1
    https://api.example.com/v1 <key> <model>
On the internet only https is used, because the screen's text and pictures go there; plain http is for this PC alone.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import oai_tools

URL, KEY, MODEL, EYES = "VIOLA_SERVER_URL", "VIOLA_SERVER_KEY", "VIOLA_SERVER_MODEL", "VIOLA_SERVER_EYES"
_HERE = {"localhost", "127.0.0.1", "::1"}
_SEES = re.compile(r"-vl|vision|llava|gemma-?[34]|qwen.?3\.\d|minicpm-v|pixtral|gpt-6|claude|gemini|flash", re.I)
_NO_CHAT = re.compile(r"embed|whisper|tts|rerank|moderation|image|audio|realtime|transcribe", re.I)


def _sample() -> str:
    """A small ordinary picture, to find out whether the model takes any. (Some refuse one of only a few points.)"""
    from PIL import Image, ImageDraw

    import brains

    img = Image.new("RGB", (224, 224), "white")
    ImageDraw.Draw(img).rectangle((60, 60, 164, 164), fill="blue")
    return brains.picture(img)


def base() -> str:
    return oai_tools.key_from_env(URL)


def key() -> str:
    return oai_tools.key_from_env(KEY)


def models() -> list[str]:
    """The one model that is used, [] while no server is set."""
    return [m] if base() and (m := oai_tools.key_from_env(MODEL)) else []


def sees() -> bool:
    return oai_tools.key_from_env(EYES) == "1"


def here(url: str) -> bool:
    """Does it run on this PC?"""
    return (urlsplit(url).hostname or "") in _HERE


def read(text: str) -> tuple[str, str, str] | str:
    """(address, key, model) out of what was pasted, or what is wrong with it."""
    parts = str(text or "").split()
    if not 1 <= len(parts) <= 3 or not re.match(r"https?://", parts[0], re.I):
        return "That isn't the address of an AI server. It looks like http://localhost:1234/v1."
    url = parts[0].rstrip("/")
    try:
        at = urlsplit(url)
        _ = at.port
    except ValueError:
        return "That isn't a proper address."
    if not at.hostname or "@" in at.netloc or at.query or at.fragment:
        return "That isn't a proper address. Put the key behind it, after a space."
    if at.scheme.lower() != "https" and not here(url):
        return "On the internet I only use https addresses: your screen's text and pictures go there. Plain http is for this PC (localhost)."
    url = re.sub(r"/(?:chat/completions|models)$", "", url)
    return url, parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else ""


def _choose(names: list[str]) -> str:
    """The first model that takes pictures by its name, else the first that chats."""
    chat = [n for n in names if not _NO_CHAT.search(n)]
    return next((n for n in chat if _SEES.search(n)), chat[0] if chat else "")


def look(url: str, token: str, model: str, http) -> dict:
    """Try the server with one tiny question. {"ok": True, "url", "model", "eyes"} or {"ok": False, "text": why}."""
    headers = {"Authorization": f"Bearer {token or 'none'}"}
    names, seen = [], 0
    for at in dict.fromkeys((url, url + "/v1") if not re.search(r"/v\d+\w*$", url) else (url,)):
        try:
            r = http.get(f"{at}/models", headers=headers, timeout=6)
            seen = r.status_code
            names = [str(m["id"]) for m in r.json()["data"]] if seen == 200 else []
        except (ValueError, KeyError, TypeError):
            names = []
        except Exception:  # noqa: BLE001  (nobody answers there)
            return {"ok": False, "text": "Nobody answers at that address. Is the server started" + ("?" if here(url) else ", and is this PC online?")}
        if names or seen in (401, 403):
            url = at
            break
    if seen in (401, 403):
        return {"ok": False, "text": "The server doesn't accept this key." if token else "This server wants a key. Paste the address, a space, and the key."}
    model = model or _choose(names)
    if not model:
        return {"ok": False, "text": "The server names no model. Load one there, or write the model's name behind the key."}

    def says(content) -> int:
        try:
            return http.post(f"{url}/chat/completions", headers=headers, json={"model": model, "messages": [{"role": "user", "content": content}], "max_tokens": 5}, timeout=60).status_code
        except Exception:  # noqa: BLE001
            return 0
    code = says([{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_sample()}"}}, {"type": "text", "text": "Say ok."}])
    eyes = code == 200
    if not eyes and code != 401:
        code = says("Say ok.")
    if code != 200:
        return {"ok": False, "text": {401: "The server doesn't accept this key.", 402: "The key is right, but this account has no credit left.", 429: "This key is at its limit just now. Try again in a minute.",
                                      404: f"The server has no model called {model[:60]}."}.get(code, f"The server is there, but {model[:60]} didn't answer.")}
    return {"ok": True, "url": url, "model": model, "eyes": eyes}
