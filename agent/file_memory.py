"""Local file index. No credentials, network calls, or original-file deletion."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

MAX_BYTES = 64 * 1024**2
DAY = 86400
SECRET = re.compile(r"(?i)(?:\b(?:otp|pin|password|passwd|passcode|one[- ]time (?:code|password)|verification code|api[_ -]?key|secret|bearer|cvv|cvc|token)\b|கடவுச்சொல்|ஓடிபி)[^\n]*")
LONG = re.compile(r"(?<!\d)(?:\d[ .\-()]*){7,}\d(?!\d)")
ALIASES = {
    "electricity": "tneb eb current minsaara minsaaram minsaram மின்சாரம் மின்கட்டணம் மின்",
    "bill": "bills receipt invoice ரசீது பில் கட்டணம்",
    "amount": "rupees rs தொகை evlo evvalavu எவ்வளவு",
    "photo": "image photos picture படம் புகைப்படம்",
    "presentation": "ppt pptx slides slide",
    "video": "clip காணொளி வீடியோ",
}
STOP = set("what which the was did about where my me sir this that from show get find please how much in of on to last endha enna antha andha iruku and file files said remember".split())


def clean(s, cap=16000):
    s = unicodedata.normalize("NFKC", str(s or "")).replace("\x00", "")
    s = re.sub(r"(?i)https?://[^\s]+[?][^\s]+|https?://[^\s]+/p/[^\s]+|(?:sk-|AIza|gsk_)[\w-]{12,}", "[private]", s)
    s = re.sub(r"(?i)\b\d{4,8}\s+(?:is\s+)?(?:your\s+)?(?:otp|pin|passcode|verification code)\b", "[private]", s)
    s = SECRET.sub("[private]", s)
    s = re.sub(r"(?<=\d)\s*,\s*(?=\d{3}\b)",",",s)
    s = LONG.sub(lambda m: "••••" + re.sub(r"\D", "", m.group())[-4:], s)
    return s[:cap].strip()


def limit(s, n):
    return s.encode("utf8")[:n].decode("utf8", "ignore")


def words(s):
    s = re.sub(r"(?<=\d),(?=\d)", "", clean(s, 700000).casefold())
    out = []
    for w in re.findall(r"[a-z0-9]+|[\u0b80-\u0bff]+", s):
        if w in STOP or len(w) < 2 and not w.isnumeric():
            continue
        out.append(w)
        for key, variants in ALIASES.items():
            if w in variants.split():
                out.append(key)
    return list(dict.fromkeys(out))


def signature(data):
    return hashlib.sha256(data).hexdigest()


def ocr(data):
    exe = shutil.which("tesseract")
    if not exe:
        script = Path(__file__).with_name("ReadImage.exe")
        if sys.platform != "win32" or not script.exists():
            return ""
        run = subprocess.run([str(script)],input=data,capture_output=True,timeout=35,creationflags=0x08000000)
        return run.stdout.decode("utf-8-sig","replace").strip() if run.returncode==0 else ""
    proc = subprocess.run([exe, "stdin", "stdout", "-l", os.getenv("VIOLA_OCR_LANG", "eng")],
                          input=data, capture_output=True, timeout=35)
    return proc.stdout.decode("utf8", "replace").strip() if not proc.returncode else ""


def extract(data, mime, transcript="", describe=None):
    """Return labelled, bounded excerpts. Optional describer must be locally configured."""
    if not data or len(data) > MAX_BYTES:
        raise ValueError("File must be between 1 byte and 64 MiB")
    mime = mime.lower().split(";")[0]
    parts = []
    if mime == "application/pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("Unlock this PDF first")
        if len(reader.pages) > 300:
            raise ValueError("Split PDFs longer than 300 pages")
        kind = "pdf"
        for i, page in enumerate(reader.pages, 1):
            parts.append((f"Page {i}", page.extract_text() or ""))
    elif mime.endswith("presentationml.presentation"):
        kind = "pptx"
        with zipfile.ZipFile(io.BytesIO(data)) as doc:
            slides = sorted((int(m[1]), n) for n in doc.namelist()
                            if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n)))
            if not slides or len(slides) > 300 or sum(doc.getinfo(n).file_size for _, n in slides) > 25000000:
                raise ValueError("Invalid or oversized presentation")
            for i, n in slides:
                xml = doc.read(n)
                if b"<!DOCTYPE" in xml.upper():
                    raise ValueError("Unsafe slide XML")
                parts.append((f"Slide {i}", " ".join(node.text or "" for node in
                              ET.fromstring(xml).iter("{http://schemas.openxmlformats.org/drawingml/2006/main}t"))))
    elif mime.startswith(("video/", "audio/", "image/")):
        kind = mime.split("/")[0]
        if kind == "image":
            parts.append(("Text", ocr(data)))
        if transcript:
            parts.append(("Transcript", transcript))
        if describe and not any(text.strip() for _,text in parts):
            parts.append(("Description", describe(data, mime)))
    elif mime.startswith("text/"):
        kind = "text"
        parts.append(("Text", data.decode("utf-8", "replace")))
    else:
        raise ValueError("Unsupported file. Convert older PowerPoint files to PPTX.")
    pages = []
    room = 600000
    for label, text in parts:
        safe = limit(" ".join(clean(text, 32000).split()), min(room, 32000))
        if safe:
            pages.append((label, safe))
            room -= len(safe.encode())
    return kind, pages


def make_card(data, mime, name, origin, now, transcript="", describe=None):
    kind, pages = extract(data, mime, transcript, describe)
    name = clean(Path(name).name, 100)
    title = name or kind.title()
    if pages:
        title = pages[0][1][:85] if not name or re.fullmatch(r"(?i)(?:img|pic|vid|dsc)[_0-9.-]*\.\w+", name) else name
    lines = [f"{k}: {v}" for k, v in pages]
    summary = limit("\n".join(lines), 13000 if kind in ("pdf", "pptx") else 1700)
    card = dict(sha256=signature(data), kind=kind, title=title, name=name, size=len(data),
                at=datetime.fromtimestamp(now, timezone.utc).isoformat(),
                what_it_shows=pages[0][1][:200] if pages else "Only file details available. No text extracted.",
                text_in_it=summary, keywords=[w for w in words(f"{name} {kind} {summary}") if len(w.encode("utf8")) <= 45][:28],
                **{"from": clean(origin, 20)})
    return card, pages


class Index:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=8)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS cards(sha TEXT PRIMARY KEY, data TEXT, pinned INTEGER DEFAULT 0, touched REAL);
            CREATE TABLE IF NOT EXISTS uses(id TEXT PRIMARY KEY, sha TEXT, at REAL, action TEXT, result TEXT);
            CREATE INDEX IF NOT EXISTS by_file ON uses(sha,at);
            CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(sha UNINDEXED, label UNINDEXED, excerpt UNINDEXED, terms);
            CREATE TABLE IF NOT EXISTS queue(id TEXT PRIMARY KEY, payload TEXT, due REAL, failures INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS copies(id TEXT PRIMARY KEY, sha TEXT, payload TEXT, expires REAL, deleted INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS expiry ON copies(deleted,expires);
            CREATE INDEX IF NOT EXISTS by_reply ON copies(json_extract(payload,'$.reply'));
            CREATE INDEX IF NOT EXISTS by_sha ON copies(sha);
            CREATE INDEX IF NOT EXISTS by_task ON copies(json_extract(payload,'$.task'));
            CREATE TABLE IF NOT EXISTS blocked(id TEXT PRIMARY KEY);
        """)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def card(self, sha):
        row = self.db.execute("SELECT * FROM cards WHERE sha=?", (sha,)).fetchone()
        if row is None:
            return None
        card = json.loads(row["data"])
        card["pinned"] = bool(row["pinned"])
        if card["text_in_it"] and len(card["text_in_it"].encode("utf8"))>11400:
            card["text_in_it"]=limit(card["text_in_it"],11400)
        uses = self.db.execute("SELECT action,result FROM uses WHERE sha=? ORDER BY at DESC LIMIT 3", (sha,)).fetchall()
        if uses:
            card.update(what_we_did=uses[0]["action"], result=uses[0]["result"])
        return card

    def remember(self, data, mime, name, origin, event, action="", result="", transcript="", describe=None, now=None):
        now = time.time() if now is None else now
        sha = signature(data)
        existing = self.card(sha)
        if not existing or not existing["text_in_it"] and (transcript or describe or mime.startswith("image/")):
            card, pages = make_card(data, mime, name, origin, now, transcript, describe)
            with self.db:
                self.db.execute("INSERT INTO cards(sha,data,touched) VALUES(?,?,?) ON CONFLICT(sha) DO UPDATE SET data=excluded.data",
                                (sha, json.dumps(card, ensure_ascii=False), now))
                self.db.execute("DELETE FROM search WHERE sha=? AND label NOT LIKE 'Task %'", (sha,))
                for label, value in [("File", f"{card['title']} {card['name']} {card['kind']} {card['at'][:10]}")] + pages:
                    self.db.execute("INSERT INTO search VALUES(?,?,?,?)", (sha, label, value, " ".join(words(value))))
        self.record(sha, event, action, result, now)
        return self.card(sha), bool(existing)

    def record(self, sha, event, action, result, at=None):
        action, result = limit(clean(action), 360), limit(clean(result), 580)
        at = time.time() if at is None else at
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO uses VALUES(?,?,?,?,?)", (event, sha, at, action, result))
            self.db.execute("UPDATE cards SET touched=max(touched,?) WHERE sha=?", (at, sha))
            label = "Task " + event
            self.db.execute("DELETE FROM search WHERE sha=? AND label=?", (sha, label))
            self.db.execute("INSERT INTO search VALUES(?,?,?,?)", (sha, label, action+" — "+result, " ".join(words(action+" "+result))))

    def find(self, query="", count=5, since=0, until=1e12):
        count = min(20, max(1, count))
        keys = words(query)[:20]
        if query.strip() and not keys:
            return []
        if keys:
            match = " OR ".join('"'+w+'"' for w in keys)
            rows = self.db.execute("""SELECT s.sha,s.label,s.excerpt FROM search s JOIN cards c ON c.sha=s.sha
              WHERE search MATCH ? AND c.touched BETWEEN ? AND ? ORDER BY rank, c.touched DESC LIMIT 160""",
              (match, since, until))
        else:
            rows = self.db.execute("SELECT sha,'','' FROM cards WHERE touched BETWEEN ? AND ? ORDER BY pinned DESC,touched DESC LIMIT ?", (since, until, count))
        found = {}
        for sha, label, excerpt in rows:
            if sha in found:
                continue
            card = self.card(sha)
            if label.startswith("Task "):
                label = "Task"
            if label and label != "File":
                loc = min((excerpt.lower().find(w) for w in keys if w in excerpt.lower()), default=0)
                card["match"] = label + ": " + excerpt[max(loc-90, 0):loc+400]
            found[sha] = card
            if len(found) == count:
                break
        return list(found.values())

    def pin(self, sha, enabled=True):
        with self.db:
            if not self.db.execute("UPDATE cards SET pinned=? WHERE sha=?", (int(enabled), sha)).rowcount:
                raise KeyError("File not found")

    def forget_local(self, sha):
        with self.db:
            for table in ("uses", "search", "cards", "copies"):
                self.db.execute("DELETE FROM "+table+" WHERE sha=?", (sha,))


def local_cli():
    import mimetypes
    req = json.loads(sys.stdin.buffer.read(65536).decode("utf-8-sig"))
    root = Path(os.getenv("VIOLA_LOCAL_MEMORY_DIR") or Path(os.environ.get("LOCALAPPDATA",Path.home()))/"Viola"/"Memory")
    with Index(root/"files.sqlite3") as index:
        op = req.get("op")
        if op == "add":
            path = Path(req["path"])
            if not path.is_file() or path.stat().st_size > MAX_BYTES:
                raise ValueError("Choose a file up to 64 MiB")
            mime = {".txt":"text/plain",".csv":"text/csv",".pptx":"application/vnd.openxmlformats-officedocument.presentationml.presentation",
                    ".pdf":"application/pdf"}.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or ""
            with path.open("rb") as source:
                data=source.read(MAX_BYTES+1)
            transcript = ""
            if mime.startswith(("video/", "audio/")):
                for ext in (".srt",".vtt"):
                    sidecar = path.with_suffix(ext)
                    if sidecar.is_file() and not sidecar.is_symlink() and sidecar.stat().st_size < 1000000:
                        transcript = sidecar.read_text("utf-8",errors="replace")
                        break
            card, duplicate = index.remember(data, mime, path.name, "desktop", os.urandom(12).hex(),
                                             "Added to File memory", "Stored locally", transcript,
                                             (lambda *_: req["ocr"]) if req.get("ocr") else None)
            return {"status":"Already remembered" if duplicate else "Saved", "items":[card]}
        if op == "link":
            if not index.card(req["sha"]):
                raise ValueError("Card no longer exists")
            index.record(req["sha"],os.urandom(12).hex(),req.get("action",""),req.get("result",""))
            return {"items":[]}
        if op == "forget":
            index.forget_local(req["sha"])
        elif op == "pin":
            index.pin(req["sha"], req.get("on", True))
        elif op != "search":
            raise ValueError("Invalid operation")
        matches=index.find(req.get("query",""), 12)
        return {"items":matches}


if __name__ == "__main__":
    try:
        print(json.dumps(local_cli()))
    except Exception as e:
        print(json.dumps({"error":str(e) if isinstance(e, ValueError) else "Unable to process this file. Check format and local dependencies."}))
