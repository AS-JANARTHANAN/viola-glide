"""Where Viola keeps its own files. The installed app sets VIOLA_DATA (a folder of the user's); a checkout keeps them here."""
import os
from pathlib import Path

DATA = Path(os.environ["VIOLA_DATA"]) if os.getenv("VIOLA_DATA") else Path(__file__).resolve().parent
TAG = os.getenv("VIOLA_TAG") or "Viola"  # names of Windows events and locks: another Viola on this PC has its own


def data(name: str) -> Path:
    return DATA / name
