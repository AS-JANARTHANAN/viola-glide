"""Read the local assistant settings once for voice, chat and screen tasks."""

from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None


def _load() -> dict:
    """Resolve settings relative to the checkout, regardless of the startup folder."""
    folder = Path(__file__).resolve().parent.parent / "config"
    path = folder / "persona.toml"
    if not path.is_file():
        path = folder / "persona.example.toml"
    text = path.read_text(encoding="utf-8-sig")
    if tomllib is not None:
        return tomllib.loads(text)

    # Both examples use just one-line quoted strings and arrays, also valid JSON.
    import json

    values = {}
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = json.loads(value)
    return values


_settings = _load()


def _strings(key: str) -> list[str]:
    """Drop blank transcription hints and preserve the configured order."""
    items = _settings.get(key, [])
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        raise ValueError(f"{key} must be a list of strings")
    return [item.strip() for item in items if item.strip()]


ASSISTANT = _settings.get("assistant_name", "").strip() or "Viola"
USER = _settings.get("user_name", "").strip()
ADDRESS = _settings.get("address", "name").strip()
if ADDRESS == "name":
    ADDRESS = USER

LANGUAGES = _strings("languages") or ["en-US"]
VOCABULARY = list(dict.fromkeys(filter(None, [ASSISTANT, USER, *_strings("custom_vocabulary")])))
SPEECH_STYLE = _settings.get("speech_style", "Speak clearly and naturally.")
CHAT_STYLE = _settings.get("chat_style", "Use plain English.")

IDENTITY = f"You are {ASSISTANT}, a personal assistant."
if USER:
    IDENTITY += f" The user's name is {USER}."
if ADDRESS:
    IDENTITY += f' When addressing the user by name or title, use "{ADDRESS}".'
else:
    IDENTITY += " Speak directly to the user without a name or title."


def greeting(hour: float) -> str:
    """Choose a greeting and omit the separator when there is no form of address."""
    if 5 <= hour < 12:
        line = _settings.get("morning", "Good morning")
    elif 12 <= hour < 16.5:
        line = _settings.get("afternoon", "Good afternoon")
    else:
        line = _settings.get("evening", "Good evening")
    return ", ".join(part for part in (line.strip(), ADDRESS) if part)
