"""SQLite document storage for the Firestore calls made by the Python agents."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum, auto
from functools import lru_cache, wraps
from pathlib import Path
from typing import NamedTuple
from uuid import uuid4


SERVER_TIMESTAMP = object()
DELETE_FIELD = object()
_MISSING = object()


class ArrayUnion(NamedTuple):
    values: list


class Increment(NamedTuple):
    value: int | float


class FieldFilter(NamedTuple):
    field_path: str
    op_string: str
    value: object


def _now():
    return datetime.now(timezone.utc)


def _utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _encode(value):
    """Tag timestamps and escape matching user keys so ordinary maps round-trip."""
    if isinstance(value, datetime):
        return {"$ts": _utc(value).isoformat()}
    if isinstance(value, dict):
        return {("$" + k if k.startswith("$") else k): _encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    return value


def _decode(data):
    if "$ts" in data:
        return datetime.fromisoformat(data["$ts"])
    return {k[1:] if k.startswith("$$") else k: v for k, v in data.items()}


def _field(data, path):
    """Distinguish a missing field from an explicit null in filters and projections."""
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            return _MISSING
        data = data[part]
    return data


def _assign(data, path, value):
    parts = path.split(".")
    for key in parts[:-1]:
        if not isinstance(data.get(key), dict):
            if value is DELETE_FIELD:
                return
            data[key] = {}
        data = data[key]
    if value is DELETE_FIELD:
        data.pop(parts[-1], None)
    else:
        data[parts[-1]] = value


def _equal(a, b):
    # True and 1 are different Firestore values.
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def _resolve(value, old, now, merge):
    """Apply transforms to the previous field value under the writer lock."""
    if value is SERVER_TIMESTAMP:
        return now
    if isinstance(value, Increment):
        return old + value.value if type(old) in (int, float) else value.value
    if isinstance(value, ArrayUnion):
        items = list(old) if isinstance(old, list) else []
        for item in value.values:
            if not any(_equal(item, x) for x in items):
                items.append(item)
        return items
    if isinstance(value, dict):
        previous = old if isinstance(old, dict) else {}
        result = previous.copy() if merge and value else {}
        for key, item in value.items():
            if item is DELETE_FIELD:
                result.pop(key, None)
            else:
                result[key] = _resolve(item, previous.get(key), now, merge)
        return result
    return value


def _matches(data, condition):
    path, op, expected = condition
    actual = _field(data, path)
    if actual is _MISSING:
        return False
    if op == "==":
        return _equal(actual, expected)
    if op == "in":
        return any(_equal(actual, item) for item in expected)
    if op == "array_contains_any":
        return isinstance(actual, list) and any(_equal(x, y) for x in actual for y in expected)
    if isinstance(expected, datetime):
        expected = _utc(expected)
    try:
        if op == "<":
            return actual < expected
        if op == ">":
            return actual > expected
        if op == ">=":
            return actual >= expected
    except TypeError:
        return False
    raise ValueError("Unsupported filter operator")


def _sort_key(value):
    """Order the scalar types used by the agents, including explicit nulls."""
    if value is None:
        return (0,)
    if isinstance(value, bool):
        return (1, value)
    if isinstance(value, (int, float)):
        return (2, value)
    if isinstance(value, datetime):
        return (3, value)
    return (4, value)


def _database_path(path=None):
    """Keep the database and its WAL files outside the checkout."""
    path = path or os.getenv("VIOLA_STORE_PATH")
    if not path:
        if os.name == "nt":
            root = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
            path = root / "Viola" / "viola.db"
        else:
            path = Path.home() / ".local" / "share" / "viola" / "viola.db"
    path = Path(path).expanduser().resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("VIOLA_STORE_PATH must be outside the repository")
    return path


def client():
    """Reuse the schema setup, with independent connections for concurrent work."""
    return _open(_database_path())


@lru_cache(maxsize=8)
def _open(path):
    return Client(path)


def _enable_wal(db):
    """Retry the initial journal switch if two processes create the file together."""
    deadline = time.monotonic() + 15
    while True:
        try:
            mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            break
        except sqlite3.OperationalError as error:
            if "locked" not in str(error) or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)
    if mode != "wal":
        raise RuntimeError("The local store requires SQLite WAL mode")


class Client:
    def __init__(self, path=None):
        self.path = _database_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(self.connect()) as db:
            _enable_wal(db)
            # A compact change log doubles as the current document table. Replacing
            # a row allocates a new sequence even if the clock hasn't advanced.
            db.executescript("""
                CREATE TABLE IF NOT EXISTS changes (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    collection TEXT NOT NULL,
                    id TEXT NOT NULL,
                    data TEXT,
                    created TEXT,
                    updated TEXT NOT NULL,
                    UNIQUE(collection, id)
                );
                CREATE INDEX IF NOT EXISTS by_collection ON changes(collection, seq);
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=15, isolation_level=None)

    @contextmanager
    def writer(self):
        """Lock before reading so only one process can claim a job or increment a field."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def collection(self, name):
        return Collection(self, name)

    def transaction(self):
        return Transaction(self)


@dataclass(frozen=True)
class Snapshot:
    reference: Document
    _data: dict | None
    read_time: datetime
    create_time: datetime | None = None
    update_time: datetime | None = None
    _seq: int = 0

    @property
    def id(self):
        return self.reference.id

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return deepcopy(self._data)

    def get(self, field):
        if not self.exists:
            return None
        value = _field(self._data, field)
        if value is _MISSING:
            raise KeyError(field)
        return deepcopy(value)


@dataclass(frozen=True)
class Document:
    parent: Collection
    id: str

    @property
    def path(self):
        return f"{self.parent.path}/{self.id}"

    def collection(self, name):
        return Collection(self.parent.client, f"{self.path}/{name}")

    def _read(self, db):
        row = db.execute("SELECT seq, data, created, updated FROM changes WHERE collection=? AND id=?",
                         (self.parent.path, self.id)).fetchone()
        if row is None or row[1] is None:
            return Snapshot(self, None, _now())
        return _snapshot(self, _now(), *row)

    def get(self, transaction=None, *, retry=None, timeout=None):
        if transaction is not None:
            return self._read(transaction.connection(self))
        with closing(self.parent.client.connect()) as db:
            return self._read(db)

    def _write(self, db, mode, fields=None):
        """Write the new version or a deletion marker in the same commit."""
        before = self._read(db)
        if mode == "create" and before.exists:
            raise FileExistsError(self.path)
        if mode == "update" and not before.exists:
            raise KeyError(self.path)
        now = _now()
        old = before._data or {}
        if mode == "delete":
            if not before.exists:
                return now
            data = None
        elif mode == "update":
            data = before.to_dict()
            for path, value in fields.items():
                _assign(data, path, _resolve(value, _field(old, path), now, False))
        elif mode == "merge" and not fields:
            data = old
        else:
            data = _resolve(fields, old, now, mode == "merge")
        body = json.dumps(_encode(data), separators=(",", ":")) if data is not None else None
        created = (before.create_time or now).isoformat() if body is not None else None
        db.execute("INSERT OR REPLACE INTO changes(collection,id,data,created,updated) VALUES(?,?,?,?,?)",
                   (self.parent.path, self.id, body, created, now.isoformat()))
        return now

    def set(self, data, merge=False, *, retry=None, timeout=None):
        with self.parent.client.writer() as db:
            return self._write(db, "merge" if merge else "set", data)

    def create(self, data):
        with self.parent.client.writer() as db:
            return self._write(db, "create", data)

    def update(self, data, *, retry=None, timeout=None):
        with self.parent.client.writer() as db:
            return self._write(db, "update", data)

    def delete(self):
        with self.parent.client.writer() as db:
            return self._write(db, "delete")

    def on_snapshot(self, callback):
        return Watch(self.parent, callback, self.id)


class Transaction:
    def __init__(self, client):
        self.client = client
        self._db = None

    def connection(self, ref):
        if self._db is None or ref.parent.client.path != self.client.path:
            raise ValueError("Expected an active transaction on this database")
        return self._db

    def update(self, ref, data):
        ref._write(self.connection(ref), "update", data)

    def set(self, ref, data, merge=False):
        ref._write(self.connection(ref), "merge" if merge else "set", data)

    def delete(self, ref):
        ref._write(self.connection(ref), "delete")


def transactional(function):
    """Commit on success and roll back all writes if the callback raises."""
    @wraps(function)
    def run(transaction, *args, **kwargs):
        with transaction.client.writer() as db:
            transaction._db = db
            try:
                return function(transaction, *args, **kwargs)
            finally:
                transaction._db = None

    return run


def _snapshot(ref, read_time, seq, data, created, updated):
    if data is None:
        return Snapshot(ref, None, read_time, _seq=seq)
    return Snapshot(ref, json.loads(data, object_hook=_decode), read_time,
                    datetime.fromisoformat(created), datetime.fromisoformat(updated), seq)


@dataclass(frozen=True)
class Query:
    """Keep chains independent so one collection can feed several queries."""

    ASCENDING = "ASCENDING"
    DESCENDING = "DESCENDING"

    client: Client
    path: str
    _filters: tuple = ()
    _order: tuple = ()
    _limit: int | None = None
    _fields: tuple | None = None

    def where(self, field_path=None, op_string=None, value=None, *, filter=None):
        condition = filter or FieldFilter(field_path, op_string, value)
        if condition.op_string not in ("==", "<", ">", ">=", "in", "array_contains_any"):
            raise ValueError("Unsupported filter operator")
        return replace(self, _filters=self._filters + (condition,))

    def order_by(self, field_path, direction=ASCENDING):
        if direction not in (self.ASCENDING, self.DESCENDING):
            raise ValueError("Unsupported ordering")
        return replace(self, _order=self._order + ((field_path, direction),))

    def limit(self, count):
        return replace(self, _limit=count)

    def select(self, field_paths):
        return replace(self, _fields=tuple(field_paths))

    def count(self, alias=None):
        return Count(self, alias)

    def _rows(self, db, read_time, after=0, doc_id=None):
        """Read a consistent SQLite snapshot, including removals on later polls."""
        sql = "SELECT id,seq,data,created,updated FROM changes WHERE collection=? AND seq>?"
        args = [self.path, after]
        if doc_id is not None:
            sql += " AND id=?"
            args.append(doc_id)
        parent = Collection(self.client, self.path)
        for key, *row in db.execute(sql, args):
            yield _snapshot(parent.document(key), read_time, *row)

    def _matches(self, doc):
        return (doc.exists and all(_matches(doc._data, f) for f in self._filters)
                and all(_field(doc._data, path) is not _MISSING for path, _ in self._order))

    def _result(self, docs):
        """Apply ordering and limit before projecting the requested fields."""
        descending = bool(self._order and self._order[-1][1] == self.DESCENDING)
        result = sorted(docs, key=lambda d: d.id, reverse=descending)
        for path, direction in reversed(self._order):
            result.sort(key=lambda d: _sort_key(_field(d._data, path)), reverse=direction == self.DESCENDING)
        result = result[:self._limit]
        if self._fields is None:
            return result
        selected = []
        for doc in result:
            data = {}
            for path in self._fields:
                value = _field(doc._data, path)
                if value is not _MISSING:
                    _assign(data, path, value)
            selected.append(replace(doc, _data=data))
        return selected

    def get(self, *, retry=None, timeout=None):
        with closing(self.client.connect()) as db:
            return self._result(doc for doc in self._rows(db, _now()) if self._matches(doc))

    def stream(self):
        return iter(self.get())

    def on_snapshot(self, callback):
        return Watch(self, callback)


class Collection(Query):
    @property
    def id(self):
        return self.path.rsplit("/", 1)[-1]

    def document(self, document_id=None):
        if document_id is None:
            document_id = uuid4().hex
        if not document_id or "/" in document_id:
            raise ValueError("Expected a single non-empty document id")
        return Document(self, document_id)

    def add(self, data, document_id=None):
        ref = self.document(document_id)
        return ref.create(data), ref

    def list_documents(self):
        with closing(self.client.connect()) as db:
            rows = db.execute("SELECT id FROM changes WHERE collection=? AND data IS NOT NULL ORDER BY id",
                              (self.path,)).fetchall()
        return (self.document(key) for key, in rows)


class CountResult(NamedTuple):
    value: int
    alias: str


class Count(NamedTuple):
    query: Query
    alias: str | None

    def get(self, *, timeout=None):
        return [[CountResult(len(self.query.get()), self.alias or "field_1")]]


class ChangeType(Enum):
    ADDED = auto()
    MODIFIED = auto()
    REMOVED = auto()


class Change(NamedTuple):
    type: ChangeType
    document: Snapshot


def _diff(previous, current):
    """Include the old snapshot for a document that left the query."""
    for key, doc in previous.items():
        if key not in current:
            yield Change(ChangeType.REMOVED, doc)
    for key, doc in current.items():
        if key not in previous:
            yield Change(ChangeType.ADDED, doc)
        elif doc._seq != previous[key]._seq:
            yield Change(ChangeType.MODIFIED, doc)


class Watch:
    """Follow the shared WAL log on a worker thread, with no locks during callbacks."""

    def __init__(self, query, callback, doc_id=None):
        self.query = query
        self.callback = callback
        self.doc_id = doc_id
        self._stopped = threading.Event()
        self._seq = 0
        self._matching = {}
        self._visible = {}
        self._thread = threading.Thread(target=self._run, name="store-watch", daemon=True)
        self._thread.start()

    def _poll(self, db, first):
        now = _now()
        # Only keep matching rows, even during the first scan of a long chat.
        latest = self._seq
        for doc in self.query._rows(db, now, self._seq, self.doc_id):
            latest = max(latest, doc._seq)
            if self.query._matches(doc):
                self._matching[doc.id] = doc
            else:
                self._matching.pop(doc.id, None)
        if not first and latest == self._seq:
            return
        docs = self.query._result(self._matching.values())
        current = {d.id: d for d in docs}
        changes = list(_diff(self._visible, current))
        self._seq = latest
        self._visible = current
        if (first or changes) and not self._stopped.is_set():
            self.callback(docs, changes, now)

    def _run(self):
        with closing(self.query.client.connect()) as db:
            first = True
            while not self._stopped.is_set():
                try:
                    self._poll(db, first)
                    first = False
                except Exception as exc:
                    # A failing listener must not stop subsequent deliveries or log its data.
                    logging.warning("Local store watch failed (%s)", type(exc).__name__)
                self._stopped.wait(0.3)

    def unsubscribe(self):
        """Stop polling, including when the callback itself cancels its watch."""
        self._stopped.set()
        if threading.current_thread() is not self._thread:
            self._thread.join()
