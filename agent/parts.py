"""Is the installed Viola complete? The setup brings a list of its files (parts.txt, written by engine/tools/stage.py); a virus scanner
or a half finished copy may have taken one away, and then something fails much later with an error nobody understands.

Only names and sizes are compared, so it takes a moment even for thousands of files. A checkout has no list and is never "incomplete".
"""
from __future__ import annotations

from pathlib import Path

LIST = "parts.txt"
ROOT = Path(__file__).resolve().parents[1]


def write(root: Path) -> int:
    """List every file under root in root/parts.txt: its size, a space, its path. Returns how many."""
    files = sorted(f for f in root.rglob("*") if f.is_file() and f != root / LIST and "comtypes/gen" not in f.as_posix())  # those Windows writes anew
    (root / LIST).write_text("".join(f"{f.stat().st_size} {f.relative_to(root).as_posix()}\n" for f in files), encoding="utf-8", newline="\n")
    return len(files)


def wrong(root: Path = ROOT) -> list[str]:
    """The files that are gone or not whole, those of Viola itself before Python's own; [] when all is well or there is no list."""
    try:
        lines = (root / LIST).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []
    out = []
    for line in lines:
        size, _, name = line.partition(" ")
        if not size.isdigit() or not name or ".." in name.split("/"):
            continue
        try:
            if (root / name).stat().st_size != int(size):
                out.append(name)
        except OSError:
            out.append(name)
    return sorted(out, key=lambda n: (n.startswith("python/"), n))
