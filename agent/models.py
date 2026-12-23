"""Which Gemini model answers, shared by everything (chat, tasks, mail, updates, urgency, web).

Why: on the free tier each model has its own tiny daily quota (20 requests/day for the flash models;
"GenerateRequestsPerDayPerProjectPerModel-FreeTier"), and one chat reply with tools is 2-4 requests. With only two
smart models Viola ran dry by morning and every answer fell to the lite model, which then said "done" without
doing anything, so he got "AI busy, try later" in chat and on calls.

So:
- Many models, each with its own quota, tried in order. A model that says "quota exhausted for today" is skipped
  until the time Google gives (retryDelay), not retried every minute. Busy (503/504) → skipped for a few minutes.
- Two chains: SMART (chat, planning) and CHEAP (mail sorting, update messages, urgency checks, titles,
  summaries). Background work starts with the lite models, so it doesn't eat the chat quota.
- generate() returns (response, model) and raises only when every model is out.
"""
from __future__ import annotations

import os
import re
import threading
import time

SMART = [m for m in [os.getenv("VIOLA_CHAT_MODEL")] if m] + [
    "gemini-3-flash-preview", "gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash",
    "gemini-flash-latest", "gemini-omni-1.2-flash", "gemini-omni-1.1-flash",
    "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-3.1-flash-lite-preview",
]
CHEAP = ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-3.1-flash-lite-preview",
         "gemini-3.5-flash", "gemini-3-flash-preview"]

_COOL: dict[str, float] = {}  # model -> when it may be tried again
_WHY: dict[str, str] = {}
_LOCK = threading.Lock()


def is_lite(model: str) -> bool:
    return "lite" in model


def usable(chain: list[str]) -> list[str]:
    """The chain without models that are cooling down; if all are, the one that comes back soonest."""
    now = time.time()
    with _LOCK:
        ok = [m for m in dict.fromkeys(chain) if _COOL.get(m, 0) <= now]
        return ok or [min(chain, key=lambda m: _COOL.get(m, 0))]


def failed(model: str, error: Exception | str) -> None:
    """Remember why a model failed and skip it for as long as that takes."""
    s = str(error)
    wait = 0.0
    if "429" in s or "RESOURCE_EXHAUSTED" in s:
        m = re.search(r"retryDelay'?:\s*'?(\d+(?:\.\d+)?)s", s)
        if "PerDay" in s or "per day" in s.lower() or "(TPD)" in s or "(RPD)" in s:
            wait = float(m.group(1)) if m else 6 * 3600  # out for today: until Google's reset
        else:
            wait = max(float(m.group(1)) if m else 60, 30)  # per-minute limit
    elif "404" in s or "NOT_FOUND" in s or "no longer available" in s:
        wait = 24 * 3600
    elif any(c in s for c in ("503", "504", "UNAVAILABLE", "DEADLINE", "500", "INTERNAL")):
        wait = 180
    elif "timed out" in s.lower() or "timeout" in s.lower():
        wait = 120
    if wait:
        with _LOCK:
            _COOL[model] = time.time() + min(wait, 24 * 3600)
            _WHY[model] = s[:80]


_BUSY = {"until": 0.0}  # Gemini as a whole is overloaded (503 / 504 / timeouts) until then


def overloaded(error: Exception | str) -> bool:
    """Google is overloaded or too slow (not a quota or a bad request): another Gemini model is likely slow too."""
    s = str(error)
    return any(c in s for c in ("503", "504", "UNAVAILABLE", "DEADLINE", "high demand")) or "timed out" in s.lower()


def gemini_overloaded(minutes: float = 5) -> None:
    with _LOCK:
        _BUSY["until"] = time.time() + minutes * 60


def gemini_busy() -> bool:
    with _LOCK:
        return _BUSY["until"] > time.time()


def ready(model: str) -> bool:
    """Not cooling down."""
    with _LOCK:
        return _COOL.get(model, 0) <= time.time()


def status() -> str:
    """For logs: which models are cooling down and for how long."""
    now = time.time()
    return ", ".join(f"{m} {int((t - now) / 60)}m" for m, t in sorted(_COOL.items(), key=lambda x: x[1]) if t > now) or "all ready"


def generate(client, contents, config=None, chain: list[str] | None = None, log=None, accept=None):
    """Ask the first usable model; on failure the next. `accept(response)` may reject an answer (returns False)
    so the next model is asked. Returns (response, model)."""
    last: Exception | None = None
    for model in usable(chain or SMART):
        try:
            r = client.models.generate_content(model=model, contents=contents, config=config)
        except Exception as e:  # noqa: BLE001
            failed(model, e)
            last = e
            if log:
                log(f"{model} failed: {str(e)[:110]}")
            continue
        if accept is None or accept(r):
            return r, model
        last = RuntimeError(f"{model}'s answer was rejected")
    raise RuntimeError(f"no model available ({status()}): {str(last)[:150]}")
