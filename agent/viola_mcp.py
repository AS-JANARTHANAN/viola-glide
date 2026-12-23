"""Viola as a tool of the Claude app: Claude thinks, Glide sees and moves. Started by the Claude app itself, on this PC.

Anthropic doesn't let other programs sign in with a Claude plan or send requests through it, so Viola doesn't. This is the other
way round: the user talks to Claude in Claude's own app, on their own plan, and Claude calls these tools (MCP over stdin and
stdout). Everything goes to the running Viola on this PC, which keeps all of its rules: it shows every step, asks the user itself
before it sends, deletes or buys, and stays out of password and banking windows. Only Python's own library is used here.

    python viola_mcp.py DATA_FOLDER
"""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

VERSION = "1.0.1"
STEP = {"type": "object", "properties": {"action": {"type": "string"}}, "required": ["action"], "additionalProperties": True}
TOOLS = [
    {"name": "glide", "description": "Do a task on the user's own Windows PC (any program, website or file) or, when the task says so, on their paired phone, "
     "with Viola's Glide: it shows you the screen, you decide the steps, it carries them out with the real mouse and keyboard. Use it when the user "
     "wants something done on their screen. Returns the screen and how to write the steps; go on with glide_steps until it says finished.",
     "inputSchema": {"type": "object", "properties": {"task": {"type": "string", "description": "What the user wants, in their own words"}}, "required": ["task"]}},
    {"name": "glide_steps", "description": "The next steps of the Glide task that is running. Send every step you are sure of in one call; you get the new screen "
     "back. Finish with {\"action\":\"done\",\"summary\":\"...\"} once the screen shows the result. An empty list only waits (for example while the user "
     "answers a question on the screen).",
     "inputSchema": {"type": "object", "properties": {
         "actions": {"type": "array", "items": STEP, "maxItems": 12},
         "plan": {"type": "array", "items": {"type": "string"}, "description": "Once, for a goal with several parts"},
         "at": {"type": "integer", "description": "The part of the plan you are on"},
         "fact": {"type": "string", "description": "Something from this screen you will need later"}}, "required": ["actions"]}},
    {"name": "glide_stop", "description": "Stop the Glide task that is running.", "inputSchema": {"type": "object", "properties": {}}},
]
CLOSED = "Viola isn't running on this PC. Ask the user to open Viola, then try again."


def ask_viola(data: Path, **req) -> dict:
    """One request to the running Viola: its port and this user's secret are in link.json."""
    try:
        link = json.loads((data / "link.json").read_text(encoding="utf-8"))
        r = urllib.request.Request(f"http://127.0.0.1:{int(link['port'])}/", json.dumps({"op": "hands", **req}).encode(),
                                   {"X-Viola": link["secret"], "Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=280) as answer:
            return json.loads(answer.read())
    except (OSError, ValueError, KeyError):
        return {"error": CLOSED}


def content(got: dict) -> dict:
    """What Viola answered, as the result of a tool."""
    if got.get("error"):
        return {"content": [{"type": "text", "text": got["error"]}], "isError": True}
    out = [{"type": "text", "text": got.get("text") or ""}]
    out += [{"type": "image", "data": s, "mimeType": "image/jpeg"} for s in got.get("shots") or []]
    return {"content": out}


def call(data: Path, name: str, given: dict) -> dict:
    """Carry out one tool call."""
    if name == "glide":
        return content(ask_viola(data, do="start", goal=str(given.get("task") or "")[:2000]))
    if name == "glide_steps":
        return content(ask_viola(data, do="steps", **{k: given[k] for k in ("actions", "plan", "at", "fact") if k in given}))
    if name == "glide_stop":
        return content(ask_viola(data, do="stop"))
    return {"content": [{"type": "text", "text": f"There is no tool {name[:40]}."}], "isError": True}


def hello(data: Path, rest: float = 10.0) -> None:
    """Tell Viola that it is in the Claude app now, as soon as it is open: its window then says so."""
    while ask_viola(data, do="hello").get("error"):
        time.sleep(rest)


def answer(data: Path, msg: dict) -> dict | None:
    """The reply to one MCP message; None when none is expected."""
    kind, given = msg.get("method"), msg.get("params") or {}
    if "id" not in msg:
        return None
    if kind == "initialize":
        threading.Thread(target=hello, args=(data,), daemon=True).start()
        result = {"protocolVersion": given.get("protocolVersion") or "2025-06-18", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "viola", "title": "Viola Glide", "version": VERSION}}
    elif kind == "tools/list":
        result = {"tools": TOOLS}
    elif kind == "tools/call":
        result = call(data, str(given.get("name")), given.get("arguments") or {})
    elif kind == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "Method not found"}}
    return {"jsonrpc": "2.0", "id": msg["id"], "result": result}


def main() -> None:
    data = Path(sys.argv[1])
    for line in sys.stdin.buffer:
        try:
            reply = answer(data, json.loads(line))
        except ValueError:
            continue
        if reply is not None:
            sys.stdout.buffer.write(json.dumps(reply).encode() + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
