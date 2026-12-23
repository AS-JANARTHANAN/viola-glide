"""Probe each provider once and keep credentials out of the results."""
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
import os
from time import perf_counter


@dataclass
class KeyStatus:
    """Store only information that setup and doctor can safely display."""

    provider: str
    state: str
    detail: str = ""
    limits: dict[str, int] = field(default_factory=dict)
    ms: int = 0


_TIMEOUT = 8
_DETAIL = {
    "paid": "Paid access is available.",
    "free": "Free access is available.",
    "invalid": "The provider rejected the key.",
    "no_credit": "The account has no credit left.",
    "rate_limited": "Rate limit reached. Try again later.",
    "unknown": "Could not determine the access level.",
    "local": "Ollama is running locally.",
}


# OpenAI answers all of these with the same status and type; only error.code tells them apart
# (developers.openai.com/api/docs/guides/error-codes).
OPENAI_STOPS = {
    "api_key_spend_limit_exceeded": "The key is right, but it has reached its own spend limit. Raise or remove the limit in OpenAI's API key settings, "
                                    "then try again. A limit of $0 blocks everything.",
    "project_spend_limit_exceeded": "The key is right, but its OpenAI project has reached its spend limit. Raise or remove it in the project's settings, "
                                    "then try again.",
    "organization_spend_limit_exceeded": "The key is right, but the OpenAI account has reached its monthly spend limit. Raise it on OpenAI's Limits page, "
                                         "then try again.",
    "organization_usage_limit_exceeded": "The key is right, but OpenAI's own usage limit for this account is reached. Ask for a higher one on OpenAI's "
                                         "Limits page.",
    "credit_balance_exhausted": "The key is right, but the credit balance of its OpenAI account is empty. A new key doesn't bring credit, and the limits "
                                "shown there are only the most you may spend. Add credit under Billing, then try again.",
}


def mask(key: str) -> str:
    """Hide short keys entirely so even a short value is never printed in full."""
    return (key[:4] if len(key) > 4 else "") + "…"


def _groq_limits(headers) -> dict[str, int]:
    """Keep only numeric quota values from the three known headers."""
    names = {
        "x-ratelimit-limit-requests": "requests_per_day",
        "x-ratelimit-remaining-requests": "requests_left",
        "x-ratelimit-limit-tokens": "tokens_per_minute",
    }
    limits = {}
    for name, value in headers.items():
        field_name = names.get(name.lower())
        if field_name and str(value).strip().isdecimal():
            limits[field_name] = int(value)
    return limits


def _state(provider, response, limits) -> str:
    """Interpret only documented signals, without copying server text."""
    code = response.status_code
    if provider == "ollama":
        return "local" if code == 200 else "unknown"
    if code == 401 or (provider == "gemini" and code in (400, 403)):
        return "invalid"
    if code == 429:
        if provider == "gemini" and "FreeTier" in response.text:
            return "free"
        if provider == "openai" and any(w in response.text for w in ("insufficient_quota", *OPENAI_STOPS)):
            return "no_credit"
        return "rate_limited"
    if code == 402:
        return "no_credit"
    if provider == "openai" and code in (400, 404) and "model" in response.text.lower():
        return "paid"  # the key and its credit are fine; only this model isn't on it (brains picks another)
    if provider == "anthropic" and code == 400 and "credit balance" in response.text.lower():
        return "no_credit"
    if code != 200:
        return "unknown"
    if provider == "groq":
        daily = limits.get("requests_per_day")
        if daily is None:
            return "unknown"
        return "free" if daily <= 1000 else "paid"
    if provider == "openrouter":
        free = response.json()["data"]["is_free_tier"]
        if not isinstance(free, bool):
            return "unknown"
        return "free" if free else "paid"
    return "paid"


def _check(provider, http, method, url, **kwargs) -> KeyStatus:
    """Time one request and discard errors that may echo a credential."""
    start = perf_counter()
    limits = {}
    if http is None:
        try:
            import httpx
        except ImportError:
            return KeyStatus(provider, "unknown", "Install httpx to check provider access.")
        http = httpx.request
    try:
        request = http if callable(http) else http.request
        response = request(method, url, timeout=_TIMEOUT, **kwargs)
        if provider == "groq":
            limits = _groq_limits(response.headers)
        state = _state(provider, response, limits)
        detail = _DETAIL[state]
        if provider == "openai" and state == "no_credit":
            detail = next((text for code, text in OPENAI_STOPS.items() if code in response.text), detail)
        if provider == "gemini" and state == "no_credit":
            detail = ("The key works, but its Gemini Prepay balance is empty. Add the minimum in Google AI Studio, Billing: Google Cloud "
                      "credits are only used while that balance is above zero.")
        if provider == "gemini" and state == "rate_limited":
            detail = "Paid key. Rate limit reached. Try again later."
    except Exception:
        state, detail = "unknown", "The provider check failed."
    return KeyStatus(provider, state, detail, limits, round((perf_counter() - start) * 1000))


def gemini(key: str, http=None) -> KeyStatus:
    """Check Pro access because its free quota is zero."""
    return _check(
        "gemini", http, "POST",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-pro-latest:generateContent",
        headers={"x-goog-api-key": key},
        json={"contents": [{"parts": [{"text": "hi"}]}], "generationConfig": {"maxOutputTokens": 1}},
    )


def groq(key: str, http=None) -> KeyStatus:
    """Read the daily quota for the small Groq model."""
    return _check(
        "groq", http, "POST", "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": "openai/gpt-oss-20b", "max_tokens": 1,
              "messages": [{"role": "user", "content": "hi"}]},
    )


def openai(key: str, http=None) -> KeyStatus:
    """Check credit with a tiny generation on a paid model: without any credit the smallest model still answers a few times a
    day, and the model list always does."""
    return _check(
        "openai", http, "POST", "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": "gpt-6.1-terra", "max_completion_tokens": 16, "reasoning_effort": "none",
              "messages": [{"role": "user", "content": "hi"}]},
    )


def anthropic(key: str, http=None) -> KeyStatus:
    """Check credit with a one-token Haiku request."""
    return _check(
        "anthropic", http, "POST", "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
        json={"model": "claude-haiku-5-5", "max_tokens": 1,
              "messages": [{"role": "user", "content": "hi"}]},
    )


def openrouter(key: str, http=None) -> KeyStatus:
    """Read the tier directly from the key metadata."""
    return _check(
        "openrouter", http, "GET", "https://openrouter.ai/api/v1/key",
        headers={"Authorization": f"Bearer {key}"},
    )


def provider_of(key: str) -> str:
    """Which provider a pasted key belongs to, from how it starts; "" when it can't be told."""
    key = (key or "").strip()
    for start, name in (("sk-ant-", "anthropic"), ("sk-or-", "openrouter"), ("gsk_", "groq"), ("AIza", "gemini"),
                        ("AQ.", "gemini"), ("sk-", "openai")):
        if key.startswith(start):
            return name
    return ""


def ollama(http=None) -> KeyStatus:
    """Check the local model endpoint without sending a key."""
    return _check("ollama", http, "GET", "http://127.0.0.1:11434/api/tags")


_PROVIDERS = {
    "gemini": ("GOOGLE_API_KEY", gemini),
    "groq": ("GROQ_API_KEY", groq),
    "openai": ("OPENAI_API_KEY", openai),
    "anthropic": ("ANTHROPIC_API_KEY", anthropic),
    "openrouter": ("OPENROUTER_API_KEY", openrouter),
}


def check_all(keys: dict, http=None) -> list[KeyStatus]:
    """Check supplied provider or environment names in parallel. Include ollama to probe locally."""
    pool = ThreadPoolExecutor(max_workers=len(_PROVIDERS) + 1)
    jobs = {}
    try:
        for name, (env, check) in _PROVIDERS.items():
            key = keys.get(name) or keys.get(env)
            if key:
                jobs[name] = pool.submit(check, key, http=http)
        if "ollama" in keys:
            jobs["ollama"] = pool.submit(ollama, http=http)
        done, _ = wait(jobs.values(), timeout=_TIMEOUT)
        return [
            job.result() if job in done else KeyStatus(
                name, "unknown", "The check timed out.", ms=round(_TIMEOUT * 1000)
            )
            for name, job in jobs.items()
        ]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def main(http=None) -> None:
    """Print one safe summary for each configured cloud key."""
    keys = {name: os.getenv(env, "").strip() for name, (env, _) in _PROVIDERS.items()}
    for status in check_all(dict(keys, ollama=True), http=http):
        shown = mask(keys[status.provider]) if keys.get(status.provider) else "(local)"
        print(status.provider, shown, status.state, status.limits, f"{status.ms} ms")


if __name__ == "__main__":
    main()
