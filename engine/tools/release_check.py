"""The last look before a release is uploaded: is everything there that belongs in it, and nothing else?

    python engine/tools/release_check.py [FOLDER_WITH_THE_RELEASE_FILES]

Without a folder only the repository is checked: links between its documents, names of a home folder, files too big for GitHub.
With one, also the files people download: the setup and the phone app, their checksums, and what is packed inside them. Nothing is
sent anywhere. Every problem is one line; the exit code is 1 when there is any.
"""
from __future__ import annotations

import hashlib
import io
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parents[2]
SETUP, PHONE, SUMS = "ViolaSetup.exe", "Viola-phone.apk", "SHA256SUMS.txt"
ALLOWED = {SETUP, PHONE, SUMS, "RELEASE_NOTES.md"}
SKIP = {".git", "target", "build", "dist", "__pycache__", ".gradle", ".venv", ".worktrees", "node_modules"}
BIGGEST = 50_000_000  # bytes; GitHub warns from here on
_LINK = re.compile(r"\]\(([^)#\s]+)|(?:src|href)=\"([^\"#]+)\"")
_HOME = re.compile(r"(?:[A-Za-z]:[\\/]+Users|/home|/Users)[\\/]+(?!YOU\b|your|name|user|me\b|x\b|runner|public|default|\.\.\.|<|\$|%|\{)[a-z][\w.-]+", re.I)
_TEXT = {".md", ".py", ".rs", ".cs", ".kt", ".kts", ".toml", ".yml", ".yaml", ".json", ".txt", ".xml", ".xaml", ".ps1", ".sh", ".html", ".svg", ""}


def files(root: Path) -> list[Path]:
    """The repository's own files, without what a build leaves behind."""
    return [f for f in sorted(root.rglob("*")) if f.is_file() and not SKIP & set(f.relative_to(root).parts[:-1])]


def repo(root: Path) -> list[str]:
    """What is wrong with the repository itself."""
    out = []
    for f in files(root):
        name = f.relative_to(root).as_posix()
        if f.stat().st_size > BIGGEST:
            out.append(f"{name}: {f.stat().st_size // 1_000_000} MB is too big for GitHub; attach it to the release instead")
            continue
        if f.suffix.lower() not in _TEXT:
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        if m := _HOME.search(text):
            out.append(f"{name}: a path with somebody's name in it ({m[0][:9]}...)")
        if f.suffix == ".md":
            out += [f"{name}: the link to {t} leads nowhere" for t in dict.fromkeys(a or b for a, b in _LINK.findall(text))
                    if not re.match(r"[a-z]+:|\.\./\.\./", t) and not (f.parent / t).exists()]
    return out


def packed(setup: bytes, wanted: list[str]) -> list[str]:
    """What is wrong inside the setup. It carries the app as a zip in itself."""
    end = setup.rfind(b"PK\x05\x06")  # where a zip ends; the program goes on behind it
    try:
        with zipfile.ZipFile(io.BytesIO(setup[:end + 22] if end >= 0 else b"")) as z:
            have = set(z.namelist())
    except zipfile.BadZipFile:
        return [f"{SETUP}: there is no app inside"]
    out = [f"{SETUP}: {n} is missing inside" for n in ("viola.exe", "ViolaDesktop.exe", "Viola.apk", "LICENSE.txt", "THIRD_PARTY_NOTICES.md", "python/pythonw.exe", *wanted) if n not in have]
    return out + [f"{SETUP}: {n} doesn't belong in it" for n in sorted(have) if re.match(r"agent/(?:.*/)?(?:test_[^/]*|testkit|run_tests)\.py$|.*\.(?:env|db|log|jks|keystore)$", n)]


def release(folder: Path, wanted: list[str]) -> list[str]:
    """What is wrong with the files people download. wanted: the program files that must be inside the setup."""
    if not folder.is_dir():
        return [f"{folder} is not a folder"]
    here = {f.name: f for f in sorted(folder.iterdir())}
    out = [f"{n}: not a release file" for n in here if n not in ALLOWED] + [f"{n} is missing" for n in (SETUP, PHONE, SUMS) if n not in here]
    if SUMS in here:
        listed = {}
        for line in here[SUMS].read_text(encoding="utf-8-sig").splitlines():
            digest, _, name = line.strip().partition(" ")
            listed[name.strip().lstrip("*")] = digest.lower()
        for n in (SETUP, PHONE):
            if n in here and listed.get(n) != hashlib.sha256(here[n].read_bytes()).hexdigest():
                out.append(f"{n}: its checksum in {SUMS} is {'wrong' if n in listed else 'missing'}")
        out += [f"{SUMS} lists {n}, which isn't there" for n in listed if n and n not in here]
    if SETUP in here:
        out += packed(here[SETUP].read_bytes(), wanted)
    if PHONE in here:
        try:
            with zipfile.ZipFile(here[PHONE]) as z:
                if "AndroidManifest.xml" not in z.namelist():
                    out.append(f"{PHONE}: this is no phone app")
        except zipfile.BadZipFile:
            out.append(f"{PHONE}: this is no phone app")
    return out


def main() -> int:
    import stage

    bad = repo(ROOT)
    if len(sys.argv) > 1:
        bad += release(Path(sys.argv[1]), [f"agent/{f}" for f in stage.sources()])
    print("\n".join(bad) or "Everything is in order.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
