"""Viola's tools on OpenAI-compatible providers (Groq, OpenRouter): same Python functions, same docstrings.

Gemini reads Viola's tools straight from the Python functions. Groq and OpenRouter speak the OpenAI format, so this
turns the same functions into OpenAI `tools` JSON (via Gemini's own declaration builder, so both see identical
names, parameters and descriptions) and runs the tool-calling loop: model asks for tools → we run them → model answers.

Providers (keys in .env; missing key = provider skipped):
    groq        GROQ_API_KEY        https://api.groq.com/openai/v1
    openrouter  OPENROUTER_API_KEY  https://openrouter.ai/api/v1
"""
from __future__ import annotations

import json
import re
import os
import time
from typing import Callable

PROVIDERS = {
    "openai": ("OPENAI_API_KEY", "https://api.openai.com/v1"),
    "anthropic": ("ANTHROPIC_API_KEY", "https://api.anthropic.com/v1"),
    "gemini": ("GOOGLE_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai"),
    "groq": ("GROQ_API_KEY", "https://api.groq.com/openai/v1"),
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1"),
    "nvidia": ("NVIDIA_API_KEY", "https://integrate.api.nvidia.com/v1"),  # build.nvidia.com, ~40 req/min, evaluation terms
}


def split(model: str) -> tuple[str, str]:
    """'groq:openai/gpt-oss-120b' -> ('groq', 'openai/gpt-oss-120b'); a bare name means Gemini."""
    if ":" in model and model.split(":", 1)[0] in (*PROVIDERS, "ollama", "server"):
        p, m = model.split(":", 1)
        return p, m
    return "gemini", model


def key(provider: str) -> str:
    """The key from agent/.env first: a stale key of the same name in the Windows environment would otherwise win
    (load_dotenv doesn't override existing variables), which happened with GROQ_API_KEY on the laptop."""
    return key_from_env(PROVIDERS[provider][0])


def key_from_env(name: str) -> str:
    """A setting from agent/.env first, then the process environment. With VIOLA_KEYS=file in .env (setup writes it) only
    the file counts, so a forgotten key in the Windows environment is never used."""
    mine = _env_file()
    if mine.get(name) or mine.get("VIOLA_KEYS") == "file":
        return (mine.get(name) or "").strip()
    return os.getenv(name, "").strip()


_ENV: dict = {"at": -1.0, "values": {}}


def _env_file() -> dict:
    """agent/.env, read again only when it changed (this is asked for on every step)."""
    from dotenv import dotenv_values

    import paths

    path = paths.data(".env")
    try:
        at = path.stat().st_mtime
    except OSError:
        return {}
    if at != _ENV["at"]:
        _ENV.update(at=at, values=dict(dotenv_values(path)))
    return _ENV["values"]


def available(provider: str) -> bool:
    return bool(key(provider))


class APIError(RuntimeError):
    pass


def chat(provider: str, model: str, messages: list[dict], tools: list[dict] | None, timeout: float = 45.0,
         **extra) -> dict:
    """POST /chat/completions with plain httpx (the openai SDK's compiled jiter DLL is blocked by Smart App Control
    on the laptop). Returns the first choice's message dict. Raises APIError with the provider's text on failure,
    so callers can see '429 ... try again in 7s'."""
    import httpx

    catalog = extra.pop("catalog", None)  # every tool: lets a call outside the shortlist be added and retried
    key_name, base = PROVIDERS[provider]
    tools = list(tools or [])
    for attempt in range(3):
        body = {"model": model, "messages": messages, **({"reasoning_effort": "none"} if provider == "openai" else {}), **extra}
        if tools:
            body.update(tools=tools, tool_choice="auto")
        r = httpx.post(f"{base}/chat/completions", json=body, timeout=timeout,
                       headers={"Authorization": f"Bearer {key(provider)}"})
        if r.status_code == 200:
            return r.json()["choices"][0]["message"]
        err = f"{r.status_code} {r.text[:1500]}"
        if r.status_code == 400 and attempt < 2:
            wanted = _wanted_tool(err, catalog or [], tools)
            if wanted:  # the model knew the right tool but the router hadn't offered it: offer it and ask again
                tools.append(wanted)
                continue
            if "Parsing failed" in err or "tool_use_failed" in err:
                continue  # a garbled tool call: one more try usually parses
        raise APIError(err[:400])
    raise APIError(err[:400])


def _short_wait(err: str, most: float = 4.0) -> float | None:
    """Seconds from a per-minute 'Please try again in 607.5ms / 2.1s' hint, if short; None for daily limits."""
    if "per day" in err or "(TPD)" in err or "(RPD)" in err:
        return None
    m = re.search(r"try again in (\d+(?:\.\d+)?)(ms|s)", err)
    if not m:
        return None
    secs = float(m.group(1)) / (1000 if m.group(2) == "ms" else 1)
    return secs + 0.2 if secs <= most else None


def _wanted_tool(err: str, catalog: list[dict], offered: list[dict]) -> dict | None:
    """The tool a rejected call named ('attempted to call tool X which was not in request', or a call while no
    tools were offered), if it's a real Viola tool not offered yet."""
    have = {t["function"]["name"] for t in offered}
    for m in re.finditer(r"""(?:call tool '|name\W{1,8})([A-Za-z_][A-Za-z0-9_]*)""", err):
        for t in catalog:
            if t["function"]["name"] == m.group(1) and m.group(1) not in have:
                return t
    return None


# --- Declarations → OpenAI tools ----------------------------------------------------------------

def _schema(s: dict) -> dict:
    out: dict = {}
    for k, v in s.items():
        if k == "type":
            out["type"] = str(v).lower()
        elif k == "properties":
            out["properties"] = {name: _schema(p) for name, p in v.items()}
        elif k == "items":
            out["items"] = _schema(v)
        elif k == "any_of":
            out["anyOf"] = [_schema(x) for x in v]
        elif k in ("required", "enum", "description", "default", "format", "minimum", "maximum"):
            out[k] = v
        elif k == "nullable" and v and "type" in s:
            pass  # handled below
    if s.get("nullable") and "type" in out:
        out["type"] = [out["type"], "null"]
    return out


def declaration_to_tool(decl) -> dict:
    d = decl.model_dump(mode="json", exclude_none=True)
    params = _schema(d["parameters"]) if d.get("parameters") else {"type": "object", "properties": {}}
    params.setdefault("properties", {})
    return {"type": "function", "function": {"name": d["name"], "description": d.get("description", ""), "parameters": params}}


def tools_from_callables(fns: list[Callable], genai_client) -> list[dict]:
    from google.genai import types

    return [declaration_to_tool(types.FunctionDeclaration.from_callable(client=genai_client, callable=f)) for f in fns]


# --- Messages ------------------------------------------------------------------------------------

def messages_from_contents(system: str, contents) -> list[dict]:
    """Gemini Content list (text parts only) → OpenAI messages. Voice notes can't go to these providers."""
    msgs = [{"role": "system", "content": system}]
    for c in contents:
        text = "".join(p.text for p in (c.parts or []) if getattr(p, "text", None))
        if not text and any(getattr(p, "inline_data", None) for p in (c.parts or [])):
            text = "(voice note)"
        if text:
            msgs.append({"role": "assistant" if c.role == "model" else "user", "content": text})
    return msgs


def has_visual(contents) -> bool:
    """The latest message carries a photo or video (Groq's models here are text only)."""
    return any((getattr(p, "inline_data", None) and not (p.inline_data.mime_type or "").startswith("audio/"))
               for c in contents[-1:] for p in (c.parts or []))


def has_audio(contents) -> bool:
    """The latest message carries audio, a photo or a video: Gemini handles those (Groq gets text only)."""
    return any(getattr(p, "inline_data", None) for c in contents[-1:] for p in (c.parts or []))


# --- Tool shortlist (fits Groq's free 8,000 tokens/minute) ----------------------------------------
# All 67 tools are ~7,600 tokens and the system prompt ~3,000, so one full request is over Groq's free per-minute limit.
# Like a JARVIS-style controller picking specialists: a small model first shortlists the tools from a one-line index
# (~1,300 tokens), then the main model sees the full prompt with only those tools (~4,500 tokens).

ROUTER_PROMPT = """You pick tools for Viola, a personal assistant (phone calls, chat, his laptop, Gmail, WhatsApp, reminders,
clients, Claude Code). Read his latest message (and the recent context) and list the tools that could be needed to
handle it, most likely first, at most {n}. Include lookups the task may need first (e.g. who_is before a message,
client_info before update_client). If it's chit-chat, thanks, or something no tool can do, return an empty list.
Reply with JSON only: {{"tools": ["name", ...]}}

Tools:
{index}"""


def tool_index(tools: list[dict]) -> str:
    lines = []
    for t in tools:
        f = t["function"]
        first = (f.get("description") or "").strip().split("\n")[0].split(". ")[0][:110]
        lines.append(f"- {f['name']}: {first}")
    return "\n".join(lines)


def shortlist(provider: str, model: str, messages: list[dict], tools: list[dict], n: int = 6,
              timeout: float = 30.0) -> list[dict]:
    """The tools a small model thinks this turn needs (never more than n). On any failure: [] (no tools)."""
    convo = [m for m in messages if m["role"] in ("user", "assistant")][-4:]
    context = "\n".join(f"{'Him' if m['role'] == 'user' else 'Viola'}: {m['content'][:300]}" for m in convo)
    msgs = [{"role": "system", "content": ROUTER_PROMPT.format(n=n, index=tool_index(tools))},
            {"role": "user", "content": context}]
    extra = {"response_format": {"type": "json_object"}}
    if "gpt-oss" in model:
        extra["reasoning_effort"] = "low"
    msg = chat(provider, model, msgs, None, timeout, **extra)
    try:
        names = json.loads(msg.get("content") or "{}").get("tools") or []
    except json.JSONDecodeError:
        names = []
    by_name = {t["function"]["name"]: t for t in tools}
    return [by_name[x] for x in dict.fromkeys(names) if x in by_name][:n]


# --- One decision (evals) and the full loop (production) ------------------------------------------

def first_decision(provider: str, model: str, messages: list[dict], tools: list[dict], timeout: float = 60.0,
                   catalog: list[dict] | None = None):
    """One model response; returns (calls [{name, args}], text, seconds). Raises on API errors."""
    t0 = time.perf_counter()
    msg = chat(provider, model, messages, tools, timeout, catalog=catalog)
    secs = time.perf_counter() - t0
    calls = []
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {"_unparsed": fn.get("arguments")}
        calls.append({"name": fn.get("name"), "args": args})
    return calls, (msg.get("content") or "").strip(), secs


def run_with_tools(provider: str, model: str | list[str], messages: list[dict], fns: list[Callable],
                   tools: list[dict] | None, max_rounds: int = 6, timeout: float = 45.0,
                   catalog: list[dict] | None = None) -> tuple[str, list[dict]]:
    """The chat loop on an OpenAI-compatible provider: runs the Python tools it asks for until it answers in text.
    `model` may be a list: each round moves to the next model, and a per-minute limit moves on at once, because each
    Groq model has its own 8,000 tokens/minute and a tool round plus the answer is ~9,000 on one model.
    Returns (text, actions) where actions = [{"tool", "args", "result"}] (same shape viola_brain logs)."""
    chain = [model] if isinstance(model, str) else list(model)
    by_name = {f.__name__: f for f in fns}
    msgs = list(messages)
    actions: list[dict] = []
    turn = 0
    for _ in range(max_rounds):
        msg, last = None, None
        for k in range(len(chain)):  # this round's model first, then the others if it's rate-limited
            m = chain[(turn + k) % len(chain)]
            try:
                msg = chat(provider, m, msgs, tools, timeout, catalog=catalog)
                turn = (turn + k + 1) % len(chain)
                break
            except APIError as e:
                last = e
                if not any(x in str(e) for x in ("429", "rate_limit", "413")):
                    raise
        if msg is None and last is not None:
            wait = _short_wait(str(last))
            if wait is not None:  # every model is at its per-minute cap for under ~4 s: wait it out once
                time.sleep(wait)
                try:
                    msg = chat(provider, chain[turn % len(chain)], msgs, tools, timeout, catalog=catalog)
                except APIError as e:
                    last = e
        if msg is None:
            raise last or APIError("no model answered")
        calls = msg.get("tool_calls") or []
        if not calls:
            return (msg.get("content") or "").strip(), actions
        msgs.append({"role": "assistant", "content": msg.get("content") or "",
                     "tool_calls": [{"id": tc["id"], "type": "function", "function": tc["function"]} for tc in calls]})
        for tc in calls:
            name = tc["function"].get("name")
            fn = by_name.get(name)
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
                result = fn(**args) if fn else f"Error: no tool named {name}"
            except Exception as e:  # noqa: BLE001
                args, result = {}, f"Error: {e}"
            text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
            actions.append({"tool": name, "args": args, "result": text[:500]})
            msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": text[:6000]})
    return "", actions


# --- Embedding router: picks tools with no chat-model tokens ---------------------------------------
# Measured on the 82 eval cases that need a tool (evals/router_recall.py): top-8 + ALWAYS found the right tool
# in 98% (LLM router: 87%), for one small embedding request instead of ~1,300 chat tokens and a round trip.

EMBED_MODEL = "gemini-embedding-001"
ALWAYS = ["start_tasks", "recall_history", "unlock"]  # multi-step jobs, "did we talk about", security code
_TOOL_VECS: dict[str, tuple[list[str], list[list[float]]]] = {}


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb or 1)


def _tool_doc(t: dict) -> str:
    f = t["function"]
    return f"{f['name'].replace('_', ' ')}: {(f.get('description') or '')[:600]}"


def embed_shortlist(genai_client, messages: list[dict], tools: list[dict], k: int = 8) -> list[dict]:
    """The k tools whose descriptions are closest to the latest message (plus ALWAYS). Tool vectors are made once
    per process (one batch request). Returns [] on any failure, so callers fall back to all tools or the LLM router."""
    from google.genai import types as gt

    try:
        sig = str(hash(tuple(_tool_doc(t) for t in tools)))
        if sig not in _TOOL_VECS:
            res = genai_client.models.embed_content(model=EMBED_MODEL, contents=[_tool_doc(t) for t in tools],
                                                    config=gt.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT"))
            _TOOL_VECS[sig] = ([t["function"]["name"] for t in tools], [e.values for e in res.embeddings])
        names, vecs = _TOOL_VECS[sig]
        last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user" and m.get("content")), "")
        prev = next((m["content"] for m in reversed(messages) if m["role"] == "assistant" and m.get("content")), "")
        query = f"{prev[-200:]} {last_user}".strip() if isinstance(last_user, str) else ""
        if not query:
            return []
        q = genai_client.models.embed_content(model=EMBED_MODEL, contents=[query],
                                              config=gt.EmbedContentConfig(task_type="RETRIEVAL_QUERY"))
        qv = q.embeddings[0].values
        ranked = sorted(range(len(names)), key=lambda i: -_cos(qv, vecs[i]))[:k]
        keep = {names[i] for i in ranked} | set(ALWAYS)
        return [t for t in tools if t["function"]["name"] in keep]
    except Exception:  # noqa: BLE001
        return []
