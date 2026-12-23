"""What a set of checked keys gives you: which models plan Glide's steps, and what to tell the user about it."""
from dataclasses import dataclass, field, replace

import brains


@dataclass
class Plan:
    """mode: paid (a picture with every step), free (the screen's text first), offline (Ollama) or none."""

    mode: str
    planner: str | None
    smart: str | None
    frames: str  # "every_step", "when_needed" or "text_only"
    advice: list[str] = field(default_factory=list)


ORDER = {"paid": brains.ORDER_PAID, "free": brains.ORDER_FREE}


def _model(provider: str, tier: str, state: str) -> str:
    if provider == "openrouter" and state == "free":
        return f"openrouter:{brains.OPENROUTER_FREE[tier][0]}"
    if provider == "server":
        return f"server:{next(iter(brains.own_server.models()), '')}"
    return f"{provider}:{brains.MODELS[provider][tier][0]}"


def choose(statuses, override: dict | None = None) -> Plan:
    """The best plan the working keys allow. The user's own settings win over it."""
    tiers = {status.provider: status.state for status in statuses}
    mode, planner, smart = "none", None, None
    for state in ("paid", "free"):
        first = next((p for p in ORDER[state] if tiers.get(p) == state), None)
        if first:
            mode, planner, smart = state, _model(first, "fast", state), _model(first, "smart", state)
            break
    if mode == "none" and "local" in (tiers.get("ollama"), tiers.get("server")):
        mode = "offline"
    frames = {"paid": "every_step", "free": "when_needed"}.get(mode, "text_only")
    if planner and not brains.sees(planner) and not brains.sees(smart):
        frames = "text_only"
    advice = []
    if mode == "none":
        advice.append("Add a working key, or start Ollama, to use Glide.")
    elif mode == "free":
        advice.append("Gemini and Groq do every task, within their daily free limits." if {"gemini", "groq"} <= set(tiers) else
                      "Your free key does every task, within its daily limit. With both Gemini and Groq, Glide is faster and lasts longer.")
    if frames == "text_only" and mode in ("paid", "free"):
        advice.append("This key has no model that sees pictures. Add a free Gemini key for apps that are drawn, like editors.")
    return replace(Plan(mode, planner, smart, frames, advice), **(override or {}))
