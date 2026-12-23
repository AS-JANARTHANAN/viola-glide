"""Runs every test file, several at a time, each with a data folder of its own. Offline: no key, no screen, no microphone.

    python agent/run_tests.py            all of them
    python agent/run_tests.py hear plan  only these

A few tests measure time, and a busy or slow PC can upset them. So a file that failed is run once more, alone, and the result says so.
A file that needs this again and again has a real fault: look at what it printed the first time.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULES = ("agent.test_keycheck", "agent.test_sync_paths", "agent.store.test_store", "agent.sync.test_sync")  # these are run from the folder above
SECONDS = 240


def starts(file: Path) -> bool:
    """Does it start its own tests? The others need unittest to start them, or nothing in them would run."""
    return "__main__" in file.read_text(encoding="utf-8")


def suites(wanted: list[str]) -> list[tuple[str, list[str], Path]]:
    """(name, arguments, folder) of the test files that are there."""
    alone = {m.rpartition(".")[2] for m in MODULES}
    found = [(p.stem, [p.name] if starts(p) else ["-m", "unittest", p.stem], HERE) for p in sorted(HERE.glob("test_*.py")) if p.stem not in alone]
    for m in MODULES:
        p = HERE.parent / (m.replace(".", "/") + ".py")
        if p.is_file():
            found.append((p.stem, ["-m", m] if starts(p) else ["-m", "unittest", m], HERE.parent))
    return [s for s in found if not wanted or s[0].removeprefix("test_") in wanted or s[0] in wanted]


def run(suite: tuple[str, list[str], Path]) -> tuple[str, bool, int, float, str]:
    """(name, passed, checks, seconds, output)"""
    name, args, folder = suite
    began = time.time()
    with tempfile.TemporaryDirectory(prefix="viola-test-", ignore_cleanup_errors=True) as data:
        env = {**os.environ, "VIOLA_DATA": data, "VIOLA_SCREEN_JOBS": "0", "VIOLA_LISTEN": "0", "PYTHONUTF8": "1", "PYTHONWARNINGS": "ignore"}
        try:
            r = subprocess.run([sys.executable, *args], cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SECONDS)
            out, good = r.stdout + r.stderr, r.returncode == 0
        except subprocess.TimeoutExpired:
            out, good = f"stopped after {SECONDS} seconds", False
    ran = re.search(r"^Ran (\d+) tests?", out, re.M)
    checks = int(ran[1]) if ran else len(re.findall(r"^\s*(?:ok|pass)\b", out, re.M | re.I))
    if good and not checks:  # a file that checks nothing must not look like one that passed
        good, out = False, "stopped: no test in it was run"
    return name, good, checks, time.time() - began, out


def main() -> int:
    todo = suites(sys.argv[1:])
    if not todo:
        print("No such test file.")
        return 2
    bad = checks = 0
    again = []
    with ThreadPoolExecutor(max(2, min(6, (os.cpu_count() or 4) // 2))) as pool:
        for name, good, n, seconds, out in pool.map(run, todo):
            checks += n
            print(f"{'ok  ' if good else 'FAIL'}  {name:<24}{n:>5} checks {seconds:6.1f} s", flush=True)
            if not good:
                again.append(next(s for s in todo if s[0] == name))
                print("\n".join(f"        {ln[:300]}" for ln in out.splitlines() if re.search(r"FAIL|Error|assert|stopped", ln)) or out[-1500:], flush=True)
    for suite in again:
        name, good, _n, seconds, out = run(suite)
        bad += not good
        print(f"{'ok  ' if good else 'FAIL'}  {name:<24} alone, a second time {seconds:6.1f} s", flush=True)
    print(f"\n{len(todo)} files, {checks} checks, {bad} files failed")
    return int(bool(bad))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
