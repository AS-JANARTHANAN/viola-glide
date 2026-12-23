"""Collects the installed app into one zip: the programs, the agent's files it really uses, and a private Python.

    python stage.py DIST OUT.zip [--forbid word]...

Run it with the Python that has agent/requirements-app.txt installed. Nothing personal can slip in: only files that git
tracks (or new source files next to them) and that viola_local.py imports are taken, and the result is searched for keys
and for the names given with --forbid.
"""
from __future__ import annotations

import ast
import importlib.metadata as md
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "agent"
sys.path.insert(0, str(AGENT))
import parts  # noqa: E402

PROGRAMS = ("ViolaDesktop.exe", "viola.exe", "ReadImage.exe", "Uninstall.exe")
LEFT_OUT = {"test", "tkinter", "idlelib", "turtledemo", "lib2to3", "ensurepip", "distutils", "site-packages", "venv", "pydoc_data", "__pycache__", "msilib", "curses"}
DLLS_OUT = re.compile(r"_?(?:test|tkinter|tcl|tk\d|ctypes_test|msi)", re.I)
ADDRESS = re.compile(rb'^REPO = "[\w.-]+/[\w.-]+"', re.M)  # the public page, where updates are looked up
KEY = re.compile(rb"(?:sk-(?:proj-|ant-|or-)?[A-Za-z0-9_-]{24,}|gsk_[A-Za-z0-9]{30,}|AIza[A-Za-z0-9_-]{33}|-----BEGIN [A-Z ]*PRIVATE KEY)")


def sources(start: str = "viola_local.py") -> list[str]:
    """Every file of the agent that the start file imports, directly or not."""
    seen, todo = set(), [start]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        base = os.path.dirname(f)
        for node in ast.walk(ast.parse((AGENT / f).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                stem = node.module or ""
                names = [stem] * bool(stem) + [f"{stem}.{a.name}".strip(".") for a in node.names]
            else:
                continue
            for name in names:
                part = name.replace(".", "/")
                for c in (f"{part}.py", f"{part}/__init__.py", f"{base}/{part}.py".lstrip("/")):
                    if (AGENT / c).is_file():
                        todo.append(c)
                        break
    if "blender_work.py" in seen:
        seen.add("blender_kit.py")  # read by Blender itself, so nobody imports it here
    return sorted(seen)


def packages() -> set[str]:
    """The packages of requirements-app.txt and what they need themselves."""
    todo = [ln.split("#")[0].strip() for ln in (AGENT / "requirements-app.txt").read_text(encoding="utf-8").splitlines()]
    done: set[str] = set()
    while todo:
        text = todo.pop()
        if not text or ";" in text and ("extra ==" in text or not _here(text.split(";", 1)[1])):
            continue
        name = re.match(r"[\w.-]+", text).group().lower().replace("_", "-")
        if name not in done:
            done.add(name)
            todo += md.requires(name) or []
    return done


def _here(marker: str) -> bool:
    """Is a requirement's condition true for this Python on Windows? A condition it doesn't know counts as true: one package
    too many is harmless, one too few breaks the installed app."""
    facts = {"platform_python_implementation": "CPython", "implementation_name": "cpython", "sys_platform": "win32",
             "platform_system": "Windows", "os_name": "nt"}
    version = lambda t: tuple(int(x) for x in re.findall(r"\d+", t)[:3])  # noqa: E731

    def one(text: str) -> bool:
        m = re.match(r"\W*(\w+)\s*(<=|>=|==|!=|<|>)\s*['\"]([^'\"]+)", text)
        if not m or m[1] not in facts and not m[1].startswith("python_"):
            return True
        a, b = (sys.version_info[:len(version(m[3]))], version(m[3])) if m[1].startswith("python_") else (facts[m[1]].lower(), m[3].lower())
        return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "==": a == b, "!=": a != b}[m[2]]
    return any(all(one(x) for x in part.split(" and ")) for part in marker.split(" or "))


def private_python(to: Path) -> None:
    """This Python without its tests, tools and other packages; python3xx._pth keeps it away from everything else on the PC."""
    base, ver = Path(sys.base_prefix), "%d%d" % sys.version_info[:2]
    to.mkdir(parents=True)
    for n in ("pythonw.exe", "python.exe", f"python{ver}.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        if (base / n).is_file():
            shutil.copy2(base / n, to / n)
    shutil.copytree(base / "Lib", to / "Lib", ignore=lambda d, names: {n for n in names if n in LEFT_OUT or n == "tests"})
    shutil.copytree(base / "DLLs", to / "DLLs", ignore=lambda d, names: {n for n in names if DLLS_OUT.match(n) or n.endswith((".ico", ".cat"))})
    (to / f"python{ver}._pth").write_text("Lib\nDLLs\nLib\\site-packages\n", encoding="ascii")
    site = to / "Lib" / "site-packages"
    site.mkdir()
    for name in sorted(packages()):
        for f in md.distribution(name).files or []:
            src = Path(str(md.distribution(name).locate_file(f)))
            if ".." in f.parts or "__pycache__" in f.parts or "tests" in f.parts or not src.is_file() or f.name in ("direct_url.json", "RECORD", "INSTALLER", "REQUESTED"):
                continue
            (site / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, site / f)
    gen = Path(importlib.util.find_spec("comtypes").origin).parent / "gen"  # Windows' own interfaces, already read: a quicker first start
    for f in gen.glob("*.py"):
        (site / "comtypes" / "gen").mkdir(exist_ok=True)
        shutil.copy2(f, site / "comtypes" / "gen" / f.name)


def blank_home(exe: Path) -> None:
    """The compilers leave the builder's home folder in the engine's error texts: the name goes, the length stays."""
    data, home = exe.read_bytes(), str(Path.home())
    for text in {home, home.replace("\\", "/")}:
        head = text[:len(text) - len(Path.home().name)]
        for code in ("utf-8", "utf-16-le"):
            data = data.replace(text.encode(code), (head + "x" * len(Path.home().name)).encode(code))
    exe.write_bytes(data)


def not_for_others(folder: Path, forbid: list[str]) -> str:
    """The first file with a key or a personal name in it, or "". The line in updates.py with the project's own public address may hold one."""
    words = [w.encode() for w in forbid] + [w.encode("utf-16-le") for w in forbid]
    for f in folder.rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            low = (ADDRESS.sub(b"", data, count=1) if f.relative_to(folder).as_posix() == "agent/updates.py" else data).lower()
            if any(w.lower() in low for w in words) or KEY.search(data) and "Lib" not in f.parts:
                return str(f.relative_to(folder))
    return ""


def check(folder: Path, forbid: list[str]) -> None:
    """Keys or personal names in any file stop the build; then the private Python has to import the whole app."""
    if bad := not_for_others(folder, forbid):
        raise SystemExit(f"Not for others: {bad}")
    with tempfile.TemporaryDirectory() as d:
        code = "import sys; sys.path.insert(0, 'agent'); import viola_local, laptop_screen, hear, phone_link, segno, pypdf, websockets.sync.server; from cryptography import x509; print('imports fine')"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("VIOLA_", "PYTHON"))}
        env.update(VIOLA_DATA=d, PYTHONDONTWRITEBYTECODE="1", VIOLA_TAG="ViolaBuild")
        r = subprocess.run([str(folder / "python" / "python.exe"), "-c", code], cwd=folder, env=env, capture_output=True, text=True, timeout=90)
        if r.returncode:
            raise SystemExit("The staged app doesn't start:\n" + r.stderr[-1500:])
        print(r.stdout.strip())


def clean(apk: Path, forbid: list[str]) -> None:
    """The same search inside the phone app, whose files are packed."""
    with zipfile.ZipFile(apk) as z:
        for n in z.namelist():
            data = z.read(n)
            if KEY.search(data) or any(w.lower().encode(c) in data.lower() for w in forbid for c in ("utf-8", "utf-16-le")):
                raise SystemExit(f"Not for others: {apk.name}/{n}")


def main() -> None:
    args = sys.argv[1:]
    forbid = [args[i + 1] for i, a in enumerate(args) if a == "--forbid"]
    dist, out = Path(args[0]).resolve(), Path(args[1]).resolve()
    with tempfile.TemporaryDirectory() as d:
        app = Path(d) / "app"
        app.mkdir()
        for n in PROGRAMS:
            shutil.copy2(dist / n, app / n)
        blank_home(app / "viola.exe")
        shutil.copy2(Path(sys.base_prefix) / "vcruntime140.dll", app)  # Python brings Microsoft's runtime; not every PC has it for viola.exe
        for f in sources():
            (app / "agent" / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(AGENT / f, app / "agent" / f)
        (app / "config").mkdir()
        shutil.copy2(ROOT / "config" / "persona.example.toml", app / "config")
        for src, name in ((ROOT / "LICENSE", "LICENSE.txt"), (ROOT / "engine" / "THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md")):
            shutil.copy2(src, app / name)
        phone = ROOT / "phone" / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
        if phone.is_file():  # Viola hands it to the phone over the Wi-Fi
            clean(phone, forbid)
            shutil.copy2(phone, app / "Viola.apk")
        else:
            print("without the phone app: build it first (phone, assembleRelease)")
        private_python(app / "python")
        check(app, forbid)
        parts.write(app)  # what "check yourself" compares the installed files with
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            files = [f for f in sorted(app.rglob("*")) if f.is_file()]
            for f in files:
                z.write(f, f.relative_to(app).as_posix())
        print(f"{len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.0f} MB -> {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
