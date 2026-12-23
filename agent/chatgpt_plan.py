"""Use the ChatGPT plan the user already pays for (Plus, Pro, Business, Go) instead of an API key.

This is OpenAI's own way for open-source programs that run on the user's machine: "Sign in with ChatGPT", ChatGPT plan usage
(developers.openai.com/siwc/token-sharing-open-source). The user signs in on OpenAI's page in their browser and allows Viola to
use the plan; Viola never sees the password. It gets a token for the public Responses API only, not for chats or the account.
How much Viola may use is set by the user at chatgpt.com/settings/usage.

What is kept: chatgpt.json in VIOLA_DATA, encrypted for this Windows user. Nothing of it is ever printed.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import http.server
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import uuid
import webbrowser

import paths

FILE = paths.data("chatgpt.json")
AUTH = "https://auth.openai.com"
API = "https://api.openai.com/v1"
PLAN = "chatgpt.tokens.use.direct"
SCOPE = f"openid profile email offline_access resource.invoke {PLAN}"
USAGE = "https://chatgpt.com/settings/usage"
WAIT = 300  # seconds the browser page may take

_lock = threading.RLock()  # one refresh at a time: every refresh replaces the token the next one needs
_kept: dict = {"at": -1.0, "data": {}}
_try: dict = {}  # the sign-in that is going on: state, text


class PlanError(RuntimeError):
    """Signing in or renewing didn't work; the text says why, for the user."""


# --- Keeping it --------------------------------------------------------------------------------------------------

class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _windows(raw: bytes, lock: bool) -> bytes:
    """Encrypted by Windows for this user (lock), or opened again."""
    crypt, kernel = ctypes.WinDLL("crypt32"), ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    room = ctypes.create_string_buffer(raw, len(raw))
    given, out = _Blob(len(raw), ctypes.cast(room, ctypes.c_void_p)), _Blob()
    work = crypt.CryptProtectData if lock else crypt.CryptUnprotectData
    if not work(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(out)):  # 1: never ask anything on the screen
        raise OSError("Windows couldn't protect the sign-in")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(out.data)


def _load() -> dict:
    """The saved sign-in, read again only when the file changed."""
    try:
        at = FILE.stat().st_mtime
        if at != _kept["at"]:
            box = json.loads(FILE.read_text(encoding="utf-8"))
            raw = base64.b64decode(box["sealed"])
            _kept.update(at=at, data=json.loads(_windows(raw, False) if os.name == "nt" else raw))
    except (OSError, ValueError, KeyError):
        _kept.update(at=-1.0, data={})
    return _kept["data"]


def _save(data: dict) -> None:
    """Written beside it and swapped in, so it is never half there."""
    raw = json.dumps(data).encode()
    new = FILE.with_suffix(".new")
    text = json.dumps({"sealed": base64.b64encode(_windows(raw, True) if os.name == "nt" else raw).decode()})
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(new, FILE)
    _kept.update(at=FILE.stat().st_mtime, data=data)


def signed_in() -> bool:
    """Is there a sign-in that may use the plan?"""
    have = _load()
    return bool(have.get("refresh_token") and PLAN in have.get("scopes", []))


def account() -> str:
    """The e-mail address of the plan that is used, to show it in Settings."""
    return _load().get("email", "") if signed_in() else ""


# --- Talking to OpenAI ---------------------------------------------------------------------------------------------

def _http():
    import brains

    return brains.client()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _identity(token: str, client_id: str, nonce: str) -> dict:
    """The claims of an ID token after checking who signed it, for whom, until when and for which sign-in."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    try:
        head, body, seal = token.split(".")
        top, claims = json.loads(_unb64(head)), json.loads(_unb64(body))
        if top.get("alg") != "RS256":
            raise ValueError("alg")
        where = _http().get(f"{AUTH}/.well-known/openid-configuration", timeout=15).json()["jwks_uri"]
        if urllib.parse.urlsplit(where).scheme != "https" or not (urllib.parse.urlsplit(where).hostname or "").endswith("openai.com"):
            raise ValueError("jwks")
        jwk = next(k for k in _http().get(where, timeout=15).json()["keys"] if k.get("kid") == top.get("kid") and k.get("kty") == "RSA")
        public = rsa.RSAPublicNumbers(int.from_bytes(_unb64(jwk["e"]), "big"), int.from_bytes(_unb64(jwk["n"]), "big")).public_key()
        public.verify(_unb64(seal), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError, KeyError, StopIteration, TypeError) as e:
        raise PlanError("OpenAI's answer couldn't be verified. Please try again.") from e
    for_us = claims.get("aud") == client_id or client_id in (claims.get("aud") if isinstance(claims.get("aud"), list) else [])
    if claims.get("iss") != AUTH or not for_us or claims.get("exp", 0) < time.time() - 60 or claims.get("nonce") != nonce or not claims.get("sub"):
        raise PlanError("OpenAI's answer doesn't belong to this sign-in. Please try again.")
    return claims


def _tokens(**form) -> dict:
    """One call to OpenAI's token endpoint. Raises PlanError with the machine-readable code as its text."""
    r = _http().post(f"{AUTH}/api/accounts/oauth/token", data={**form, "resource": API}, timeout=20)
    if r.status_code == 200:
        return r.json()
    try:
        error = r.json().get("error")
        code = error.get("code") if isinstance(error, dict) else error
    except ValueError:
        code = ""
    raise PlanError(str(code or f"http_{r.status_code}")[:60])


def _record(old: dict, got: dict) -> dict:
    """The saved sign-in with the tokens of a new answer, all replaced together."""
    return {**old, "access_token": got["access_token"], "refresh_token": got.get("refresh_token") or old.get("refresh_token", ""),
            "id_token": got.get("id_token") or old.get("id_token", ""), "until": time.time() + float(got.get("expires_in") or 3600),
            "scopes": str(got["scope"]).split() if got.get("scope") else old.get("scopes", [])}


_DEAD = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"}


def token(fresh: bool = False) -> str:
    """The access token for a request, renewed when it is about to end (or fresh: right now). "" when nobody is signed in."""
    have = _load()
    if not signed_in():
        return ""
    if not fresh and have.get("until", 0) > time.time() + 120:
        return have["access_token"]
    was = have.get("access_token")
    with _lock:
        have = _load()
        if have.get("access_token") != was and have.get("until", 0) > time.time() + 120:
            return have["access_token"]  # someone else has just renewed it
        try:
            got = _tokens(grant_type="refresh_token", client_id=have["client_id"], refresh_token=have["refresh_token"])
        except PlanError as e:
            if str(e) in _DEAD:  # taken back in ChatGPT's settings, or a month without use
                _save({k: v for k, v in have.items() if k not in ("access_token", "refresh_token", "id_token", "scopes")})
            return ""
        except Exception:  # noqa: BLE001 - no connection: what is there may still work
            return have.get("access_token", "") if have.get("until", 0) > time.time() else ""
        _save(_record(have, got))
        return got["access_token"]


def models() -> list[str]:
    """The models of this plan as OpenAI lists them for a picker, best first."""
    r = _http().get(f"{API}/models", headers={"Authorization": f"Bearer {token()}"}, timeout=10)
    data = r.json() if r.status_code == 200 else {}
    rows = data.get("models") or []
    return [m["slug"] for m in rows if m.get("slug") and m.get("visibility", "list") == "list"] or [m["id"] for m in data.get("data") or [] if m.get("id")]


# --- Signing in ----------------------------------------------------------------------------------------------------

# Glide's own mark (branding/glide), for the page Viola shows after OpenAI's: on OpenAI's own page an app can only set its name.
_LOGO = ("<svg viewBox='0 0 256 256' width=96 height=96 role=img aria-label=Glide><linearGradient id=a x1=0 y1=1 x2=1 y2=0><stop stop-color='#9A63FF'/>"
         "<stop offset=1 stop-color='#E6CCFF'/></linearGradient><path fill='url(#a)' d='"
         "M17.92 195.01 C37.53 165.32 70.13 152.32 103.76 145.66 C124.93 141.47 146.50 139.88 166.90 132.34 C196.32 121.46 215.53 103.53 230.61 76.17 C233.34 71"
         ".22 235.60 66.03 238.08 60.99 C233.06 64.51 228.24 68.30 223.11 71.65 C205.83 82.96 186.86 91.87 167.31 98.46 C124.86 112.78 81.60 114.31 47.16 147.18"
         " C40.50 153.53 34.78 160.87 29.87 168.63 C24.68 176.84 20.60 185.68 17.92 195.01 Z"
         "'/><path fill='#9D6CFF' d='"
         "M38.90 188.49 C54.13 179.92 73.37 179.03 90.53 179.67 C102.05 180.09 113.64 181.11 125.15 179.85 C140.73 178.14 155.84 170.94 167.10 160.05 C174.49 15"
         "2.91 180.23 144.91 185.13 135.94 C180.98 137.82 176.99 140.03 172.81 141.85 C161.54 146.75 149.42 149.84 137.37 152.09 C125.22 154.36 112.88 155.34 10"
         "0.71 157.46 C77.97 161.42 54.05 170.34 38.90 188.49 Z"
         "'/></svg>")
_PAGE = ("<!doctype html><meta charset=utf-8><title>Viola</title><body style='background:#1c1d20;color:#ededf0;font:18px Segoe UI,sans-serif;"
         "display:grid;place-items:center;height:95vh;text-align:center'><div>" + _LOGO + "<h2>{0}</h2><p style='color:#a9aab2'>{1}</p></div>")


def _listen(expected: str):
    """A one-time listener on this PC for the way back from the browser: (server, box that gets the answer)."""
    box: dict = {}

    class Back(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a) -> None:
            pass

        def do_GET(self) -> None:
            at = urllib.parse.urlsplit(self.path)
            said = {k: v[0] for k, v in urllib.parse.parse_qs(at.query).items()}
            mine = at.path == "/auth/callback" and secrets.compare_digest(said.get("state", ""), expected)
            if mine and not box:
                box.update(said)
            page = _PAGE.format("You can close this page", "Go back to Viola.") if mine else _PAGE.format("Nothing to do here", "")
            self.send_response(200 if mine else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())

    server = http.server.HTTPServer(("127.0.0.1", 0), Back)
    server.timeout = 0.5
    return server, box


def _address(have: dict, state: str, nonce: str, verifier: str, back: str) -> str:
    """OpenAI's sign-in page for a first sign-in, or for the account that was used before."""
    ask = {"client_id": have.get("client_id") or "dynamic_agent_client", "ext_agent_host_id": have["host"], "response_type": "code", "redirect_uri": back,
           "scope": SCOPE, "resource": API, "state": state, "nonce": nonce, "code_challenge_method": "S256",
           "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest())}
    if not have.get("client_id"):
        ask["agent_name_hint"] = "Viola"
    elif have.get("id_token"):
        ask["id_token_hint"] = have["id_token"]
    return f"{AUTH}/api/accounts/authorize?{urllib.parse.urlencode(ask)}"


def sign_in(open_page=webbrowser.open, stopped=lambda: False) -> str:
    """The whole sign-in, start to end: opens the browser and waits. Returns the e-mail address; raises PlanError."""
    have = dict(_load())
    if not have.get("host"):
        have["host"] = f"urn:uuid:{uuid.uuid4()}"  # this PC for OpenAI's usage page; says nothing about the user
        _save(have)
    state, nonce, verifier = (secrets.token_urlsafe(n) for n in (24, 24, 48))
    server, box = _listen(state)
    back = f"http://127.0.0.1:{server.server_address[1]}/auth/callback"
    try:
        open_page(_address(have, state, nonce, verifier, back))
        end = time.time() + WAIT
        while not box and time.time() < end:
            if stopped():
                raise PlanError("Stopped.")
            server.handle_request()
    finally:
        server.server_close()
    if not box:
        raise PlanError("Nobody signed in on the page. Try again when you are ready.")
    if box.get("error"):
        raise PlanError("You didn't allow it on OpenAI's page, so nothing changed." if box["error"] == "access_denied" else "OpenAI's page reported a problem. Please try again.")
    client_id = box.get("client_id") or have.get("client_id", "")
    if not client_id or client_id == "dynamic_agent_client" or have.get("client_id") not in (None, client_id):
        raise PlanError("The sign-in wasn't completed. Please try again.")
    try:
        got = _tokens(grant_type="authorization_code", client_id=client_id, code=box.get("code", ""), code_verifier=verifier, redirect_uri=back)
        who = _identity(got["id_token"], client_id, nonce)
    except KeyError as e:
        raise PlanError("OpenAI's answer was incomplete. Please try again.") from e
    if have.get("subject") not in (None, who["sub"]):
        raise PlanError("That is another ChatGPT account. Remove the first one in Settings, then sign in again.")
    new = _record({**have, "client_id": client_id, "subject": who["sub"], "email": who.get("email", "")}, got)
    _save(new)
    if PLAN not in new["scopes"]:
        raise PlanError("You are signed in, but Viola wasn't allowed to use your plan. Sign in again and allow it.")
    return new["email"]


def start(done=lambda: None) -> dict:
    """Begin signing in, in the background; ask state() how it goes. A new try ends the one before it."""
    mine = {"state": "waiting", "text": "Sign in on the page that opened in your browser, then come back here."}
    _try.clear()
    _try.update(now=mine)

    def work() -> None:
        try:
            email = sign_in(stopped=lambda: _try.get("now") is not mine)
            done()
            mine.update(state="ok", text=f"You're using your ChatGPT plan{f' ({email})' if email else ''}. Viola's AI steps count towards it.")
        except PlanError as e:
            words = str(e) if " " in str(e) else "OpenAI didn't accept the sign-in. Please try again."
            mine.update(state="failed", text=words)
        except Exception as e:  # noqa: BLE001
            print(f"[plan] sign-in: {type(e).__name__}", flush=True)
            mine.update(state="failed", text="I couldn't reach OpenAI. Check the internet connection and try again.")
    threading.Thread(target=work, daemon=True).start()
    return state()


def state() -> dict:
    """How the sign-in is going: waiting, ok, failed or none."""
    return dict(_try.get("now") or {"state": "none", "text": ""})


def cancel() -> None:
    """The user closed the page or changed their mind."""
    _try.clear()


def sign_out() -> bool:
    """End it at OpenAI too and forget the tokens. False when OpenAI couldn't be told (then: ChatGPT, Settings, Usage)."""
    cancel()
    have, told = _load(), True
    if have.get("refresh_token"):
        try:
            where = _http().get(f"{AUTH}/.well-known/openid-configuration", timeout=8).json()["revocation_endpoint"]
            told = _http().post(where, data={"token": have["refresh_token"], "token_type_hint": "refresh_token", "client_id": have["client_id"]},
                                timeout=8).status_code == 200
        except Exception:  # noqa: BLE001
            told = False
    if have:
        _save({"host": have["host"]} if have.get("host") else {})
    return told


# --- Asking --------------------------------------------------------------------------------------------------------

def body(model: str, system: str, user: str, shots: list[str], as_json: bool, smart: bool) -> dict:
    """A Responses request in the form this route takes: streamed, not stored, no limits or temperatures."""
    content = [{"type": "input_image", "image_url": "data:image/jpeg;base64," + s} for s in shots] + [{"type": "input_text", "text": user}]
    if as_json and "json" not in user.lower():  # OpenAI refuses a JSON answer unless the message itself, not only the instructions, says the word
        content.append({"type": "input_text", "text": "Answer in JSON."})
    return {"model": model, "instructions": system, "input": [{"role": "user", "content": content}], "store": False, "stream": True,
            "reasoning": {"effort": "low" if smart else "none"}, **({"text": {"format": {"type": "json_object"}}} if as_json else {})}


def piece(event: dict) -> str:
    """The new words in one event of the stream. Raises PlanError when the request failed on the way."""
    kind = event.get("type")
    if kind == "response.output_text.delta":
        return event.get("delta") or ""
    if kind in ("response.failed", "response.incomplete", "error"):
        said = event.get("response") or event
        error = said.get("error") or said.get("incomplete_details") or event
        error = error if isinstance(error, dict) else {"message": str(error)}
        code = " ".join(dict.fromkeys(str(error[k]) for k in ("code", "reason", "type", "message") if error.get(k) and error[k] != "error")) or "unknown"
        raise PlanError(("429 " if re.search(r"limit|quota|too many", code, re.I) else "503 ") + re.sub(r"[^\w .-]", "", code)[:160])
    return ""
