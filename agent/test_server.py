"""The user's own AI server, against a small made-up one on this PC.

    python test_server.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.update(VIOLA_DATA=tempfile.mkdtemp(prefix="viola-server-"), VIOLA_SCREEN_JOBS="0", VIOLA_LISTEN="0")

import viola_local  # noqa: E402  (first: it chooses the local store)
import brains  # noqa: E402
import keycheck  # noqa: E402
import modes  # noqa: E402
import own_server  # noqa: E402
import screen_plan  # noqa: E402

fails = 0


def check(name: str, ok, note="") -> None:
    global fails
    fails += not ok
    print(("ok    " if ok else "FAIL  ") + name + (f"   {note}" if not ok else ""), flush=True)


class Server(BaseHTTPRequestHandler):
    """Models, a key when one is set, and answers like LM Studio's: no json_object, pictures only for a model that sees."""

    models, key, asked = ["text-embedding-1", "small-7b", "qwen2-vl-7b"], "", []

    def log_message(self, *_a) -> None:
        pass

    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _denied(self) -> bool:
        if self.key and self.headers.get("Authorization") != f"Bearer {self.key}":
            self._send(401, {"error": "bad key"})
            return True
        return False

    def do_GET(self) -> None:  # noqa: N802
        if not self._denied():
            self._send(200, {"data": [{"id": m} for m in self.models]}) if self.path == "/v1/models" else self._send(404, {"error": "no"})

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self._denied():
            return
        Server.asked.append(body)
        if body["model"] not in self.models:
            return self._send(404, {"error": "no such model"})
        if body.get("response_format"):
            return self._send(400, {"error": "'response_format.type' must be 'json_schema' or 'text'"})
        for part in body["messages"][-1]["content"] if isinstance(body["messages"][-1]["content"], list) else []:
            if part["type"] == "image_url" and ("vl" not in body["model"] or min(brains.size_of(part["image_url"]["url"].partition(",")[2])) < 28):
                return self._send(400, {"error": "no picture this model can see"})
        said = '{"action":"done","summary":"ok"}'
        if not body.get("stream"):
            return self._send(200, {"choices": [{"message": {"content": said}}]})
        self.send_response(200)
        self.end_headers()
        for part in (said[:12], said[12:]):
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": part}}]}).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


def reading() -> None:
    for text, want in {"http://localhost:1234/v1": ("http://localhost:1234/v1", "", ""), "http://127.0.0.1:8080/": ("http://127.0.0.1:8080", "", ""), "https://api.example.com/v1 abc123 some-model": ("https://api.example.com/v1", "abc123", "some-model"),
                       "https://api.example.com/v1/chat/completions abc": ("https://api.example.com/v1", "abc", "")}.items():
        check(f"understood: {text}", own_server.read(text) == want, own_server.read(text))
    for text in ("", "hello", "ftp://example.com", "http://example.com/v1", "http://192.168.1.5:1234/v1", "http://localhost.example.com/v1", "https://me:word@example.com", "https://example.com/v1?key=abc", "https://a b c d", "http://[::1", "https://"):
        check(f"not used: {text or 'nothing'}", isinstance(own_server.read(text), str), own_server.read(text))


def with_keys() -> None:
    """The server beside other keys, which is what most users will have."""
    first = lambda big: [x.partition(":")[0] for x in brains.chain("fast", big)][0]  # noqa: E731
    row = lambda: [x for x in dict.fromkeys(x.partition(":")[0] for x in brains.chain("fast"))]  # noqa: E731
    plan = lambda: modes.choose([keycheck.KeyStatus(k, v) for k, v in brains.tiers().items()])  # noqa: E731
    os.environ["GOOGLE_API_KEY"] = "x" * 20
    viola_local.save(GOOGLE_API_KEY="x" * 20)
    brains.save_tiers({"gemini": "free"})
    check("beside a free key: it takes the big tasks, the free key the everyday ones", first(True) == "server" and first(False) == "gemini" and brains.tiers()["gemini"] == "free" and not brains.missing(), (brains.tiers(), row()))
    check("the plan names it", plan().mode == "paid" and plan().planner == "server:m" and plan().smart == "server:m", plan())
    viola_local.save(VIOLA_SERVER_EYES="0")
    check("one that can't see comes after the free keys and is not \u201cpaid\u201d", brains.tiers()["server"] == "free" and row() == ["gemini", "server"] and not brains.paid() and not brains.rich(), (brains.tiers(), row()))
    viola_local.save(VIOLA_SERVER_URL="http://localhost:1234/v1", VIOLA_SERVER_EYES="1")
    check("one on this PC too", row() == ["gemini", "server"] and plan().mode == "free" and plan().planner.startswith("gemini:"), (row(), plan()))
    brains.save_tiers({"gemini": "paid"})
    check("a paid Gemini key stays first", row() == ["gemini", "server"] and plan().planner.startswith("gemini:"), row())
    seen: list = []
    old, brains._streamed = brains._streamed, lambda _p, _u, _h, _b, timeout, _f: (seen.append(timeout), (None, "ok"))[1]
    brains.ask("server:m", "s", "u", feed=lambda t: False, timeout=12)
    brains.ask("gemini:x", "s", "u", feed=lambda t: False, timeout=12)
    brains._streamed = old
    check("a model on this PC gets more time to begin", seen == [45.0, 12], seen)
    viola_local.save(GOOGLE_API_KEY=None)
    os.environ.pop("GOOGLE_API_KEY", None)


def using(url: str) -> None:
    ask = lambda text, save=True: viola_local.check_key({"key": text, "save": save})  # noqa: E731
    r = ask(url, save=False)
    check("looked at first, nothing kept", r["ok"] and not own_server.models(), r)
    r = ask(url)
    check("the address is enough: /v1 and a model that sees are found", r["ok"] and own_server.base() == url + "/v1" and own_server.models() == ["qwen2-vl-7b"] and own_server.sees(), (r, own_server.base()))
    check("it counts as on this PC", brains.tiers() == {"server": "local"} and brains.chain("fast") == ["server:qwen2-vl-7b"], (brains.tiers(), brains.chain("fast")))
    check("the plan is offline, not \u201cno key\u201d", modes.choose([keycheck.KeyStatus("server", "local")]).mode == "offline")
    row = viola_local.status({})["keys"]
    check("Settings show it with its model", row == [{"provider": "server", "name": "Your own server", "state": "own", "who": "qwen2-vl-7b"}], row)
    Server.asked.clear()
    said = brains.ask("server:qwen2-vl-7b", "system", "user", [own_server._sample()])
    check("an answer comes, the format it doesn't know is left out", json.loads(said)["action"] == "done" and len(Server.asked) == 2 and "response_format" not in Server.asked[-1], said)
    brains.ask("server:qwen2-vl-7b", "system", "user")
    check("and is not tried again the next time", len(Server.asked) == 3)
    acts, model = screen_plan.decide("press play", [], {"pkg": "x.exe", "screen": "1 [button] Play", "mode": "drive"})
    check("Glide's own step goes to it", acts[0]["action"] == "done" and "qwen2-vl" in model, (acts, model))
    r = ask(f"{url}/v1 none small-7b")
    check("another model by its name, and it can't see", r["ok"] and own_server.models() == ["small-7b"] and not brains.sees("server:small-7b") and "can't see" in r["text"], r)
    before = own_server.models()
    check("a model that isn't there", "no model called" in ask(f"{url}/v1 none big-900b")["text"] and own_server.models() == before)
    Server.key = "right-key"
    check("it says when a key is needed", "wants a key" in ask(url)["text"])
    check("and when it is wrong", "doesn't accept" in ask(f"{url} wrong-key")["text"])
    r = ask(f"{url} right-key")
    check("the key goes behind the address", r["ok"] and own_server.key() == "right-key" and "right-key" not in json.dumps(r) + json.dumps(viola_local.status({})), r)
    Server.key, Server.models = "", ["text-embedding-1"]
    check("no model that chats", "names no model" in ask(url)["text"])
    check("nobody there", "Nobody answers" in ask("http://127.0.0.1:9")["text"])
    viola_local.forget_key({"provider": "server"})
    check("removed again, with its key", not own_server.base() and not own_server.key() and brains.tiers() == {})
    viola_local.save(VIOLA_SERVER_URL="https://api.example.com/v1", VIOLA_SERVER_MODEL="m", VIOLA_SERVER_KEY="k", VIOLA_SERVER_EYES="1")
    check("one on the internet that sees counts as paid", brains.tiers() == {"server": "paid"} and brains.ORDER_PAID[-1] == "server")
    with_keys()
    check("a real key is still a key", viola_local.check_key({"key": "hello world"})["state"] == "invalid" and viola_local.check_key({"key": "x" * 30})["state"] == "which")


if __name__ == "__main__":
    reading()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    using(f"http://127.0.0.1:{httpd.server_port}")
    print(f"\n{fails} failed", flush=True)
    os._exit(1 if fails else 0)
