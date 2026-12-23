"""Offline checks for the Python store, including independent brain and voice processes."""

import multiprocessing
import os
import queue
import sqlite3
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from . import firestore as fs, local


def _watch_process(pipe):
    """Send only plain values back to the parent after each document callback."""
    def changed(docs, changes, read_time):
        pipe.send(([d.to_dict() for d in docs], [c.type.name for c in changes]))

    ref = fs.client().collection("jobs").document("shared")
    watch = ref.on_snapshot(changed)
    try:
        pipe.recv()
    except EOFError:
        pass  # The parent closes its end to stop the watch.
    finally:
        watch.unsubscribe()
        pipe.close()


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "db" / "viola.db"
        env = patch.dict(os.environ, VIOLA_STORE="local", VIOLA_STORE_PATH=str(self.path))
        env.start()
        self.addCleanup(env.stop)
        modules = patch.dict(sys.modules, {"firebase_admin": None})
        modules.start()
        self.addCleanup(modules.stop)
        self.db = fs.client()
        self.jobs = self.db.collection("jobs")

    def test_selection(self):
        # Application modules use top-level imports when launched from agent/.
        agent = str(Path(__file__).resolve().parents[1])
        with patch.object(sys, "path", [agent, *sys.path]):
            import wa_tools

        self.assertEqual(wa_tools.database().path, self.path.resolve())
        self.assertIs(fs.SERVER_TIMESTAMP, local.SERVER_TIMESTAMP)
        for mode in (None, "firestore"):
            with self.subTest(mode=mode), patch.dict(os.environ, {}, clear=True):
                if mode:
                    os.environ["VIOLA_STORE"] = mode
                sdk = Mock()
                sdk.get_app.side_effect = [ValueError(), object()]
                with patch.dict(sys.modules, firebase_admin=sdk):
                    self.assertIs(fs.SERVER_TIMESTAMP, sdk.firestore.SERVER_TIMESTAMP)
                    self.assertIs(fs.transactional, sdk.firestore.transactional)
                    self.assertIs(wa_tools.database(), sdk.firestore.client.return_value)
                    wa_tools.database()
                    sdk.initialize_app.assert_called_once_with(None)
                    self.assertEqual(sdk.firestore.client.call_count, 2)

    def test_location_and_wal(self):
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        with self.assertRaises(ValueError):
            local.Client(Path(__file__).parent / "blocked.db")
        del os.environ["VIOLA_STORE_PATH"]
        if os.name == "nt":
            os.environ["LOCALAPPDATA"] = str(self.path.parent)
            expected = self.path.parent / "Viola" / "viola.db"
        else:
            expected = Path.home() / ".local" / "share" / "viola" / "viola.db"
        self.assertEqual(local._database_path(), expected.resolve())

    def test_documents_and_subcollections(self):
        ref = self.jobs.document()
        self.assertNotEqual(ref.id, self.jobs.document().id)
        self.assertFalse(ref.get().exists)
        self.assertIsNone(ref.get().to_dict())
        with self.assertRaises(KeyError):
            ref.update({"value": 1})
        ref.create({"value": 1})
        with self.assertRaises(FileExistsError):
            ref.create({"value": 2})
        self.assertEqual(ref.get().get("value"), 1)
        chunks = ref.collection("chunks")
        when, child = chunks.add({"items": [1]})
        snap = child.get(timeout=6)
        self.assertEqual(snap.create_time, when)
        self.assertEqual(snap.update_time, when)
        self.assertEqual(snap.reference, child)
        self.assertEqual(snap.id, child.id)
        self.assertEqual(child.path, f"jobs/{ref.id}/chunks/{child.id}")
        self.assertEqual(list(chunks.list_documents()), [child])
        snap.to_dict()["items"].append(2)
        self.assertEqual(snap.get("items"), [1])
        self.assertEqual([d.id for d in self.jobs.stream()], [ref.id])
        ref.delete()
        ref.delete()
        self.assertEqual(self.jobs.get(), [])
        self.assertTrue(child.get().exists)
        child.delete()
        self.assertEqual(list(chunks.list_documents()), [])

    def test_writes_and_timestamps(self):
        ref = self.jobs.document("row")
        at = datetime(2025, 1, 2, 6, tzinfo=timezone(timedelta(hours=4)))
        ref.set({"card": {"pinned": False, "keys": ["a"], "at": fs.SERVER_TIMESTAMP},
                 "dates": [at], "approval": True, "count": 3, "literal": {"$ts": "ordinary"}})
        first = ref.get()
        self.assertEqual(first.get("card.at"), first.create_time)
        self.assertIs(first.get("card.at").tzinfo, timezone.utc)
        self.assertEqual(first.get("dates")[0].hour, 2)
        self.assertEqual(first.get("literal"), {"$ts": "ordinary"})
        ref.set({"card": {"title": "test"}, "approval": fs.DELETE_FIELD}, merge=True, retry=None, timeout=10)
        ref.update({"card.pinned": True, "card.keys": fs.ArrayUnion(["a", "b", "b"]),
                    "count": fs.Increment(2), "updated": fs.SERVER_TIMESTAMP}, retry=None, timeout=15)
        snap = local.Client(self.path).collection("jobs").document("row").get()
        self.assertEqual(snap.create_time, first.create_time)
        self.assertEqual(snap.update_time, snap.get("updated"))
        self.assertIsInstance(datetime.now(timezone.utc) - snap.update_time, timedelta)
        self.assertEqual(snap.get("count"), 5)
        self.assertTrue(snap.get("card.pinned"))
        self.assertEqual(snap.get("card.title"), "test")
        self.assertEqual(snap.get("card.keys"), ["a", "b"])
        self.assertNotIn("approval", snap.to_dict())
        ref.update({"card.pinned": fs.DELETE_FIELD})
        with self.assertRaises(KeyError):
            ref.get().get("card.pinned")
        ref.update({"card": {"only": True}})
        self.assertEqual(ref.get().get("card"), {"only": True})
        ref.set({"other": 1})
        self.assertEqual(ref.get().to_dict(), {"other": 1})

    def test_queries(self):
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        for i, state in enumerate(("new", "done", "new", "queued")):
            self.jobs.document(str(i)).set({"state": state, "at": start + timedelta(seconds=i),
                                            "card": {"keys": [str(i)], "rank": i}})
        self.jobs.document("missing").set({"state": "new"})
        active = self.jobs.where(filter=fs.FieldFilter("state", "in", ["new", "queued"]))
        newest = active.order_by("at", direction=fs.Query.DESCENDING).limit(2)
        self.assertEqual([d.id for d in newest.get(timeout=12)], ["3", "2"])
        self.assertEqual(newest.count().get()[0][0].value, 2)
        self.assertEqual(active.count(alias="total").get()[0][0].value, 4)
        self.assertEqual(self.jobs.count().get()[0][0].value, 5)
        result = newest.select(["card.rank", "absent"]).get()
        self.assertEqual(result[0].to_dict(), {"card": {"rank": 3}})
        self.assertEqual(newest.select([]).get()[0].to_dict(), {})
        keys = self.jobs.where(filter=fs.FieldFilter("card.keys", "array_contains_any", ["1", "3"]))
        self.assertEqual([d.id for d in keys.stream()], ["1", "3"])
        middle = self.jobs.where("at", ">=", start).where("at", "<", start + timedelta(seconds=3))
        self.assertEqual([d.id for d in middle.where("state", "==", "new").stream()], ["0", "2"])
        self.assertEqual([d.id for d in middle.where("at", ">", start).get()], ["1", "2"])

    def test_only_one_worker_claims_and_errors_roll_back(self):
        ref = self.jobs.document("claim")
        ref.set({"state": "new"})

        @fs.transactional
        def claim(tx, job):
            data = job.get(transaction=tx).to_dict()
            if data["state"] == "new":
                tx.update(job, {"state": "queued", "claimed": fs.SERVER_TIMESTAMP})
                return data

        ready = threading.Barrier(2, timeout=10)

        def worker():
            ready.wait()
            return claim(self.db.transaction(), ref)

        with ThreadPoolExecutor(max_workers=2) as pool:
            workers = [pool.submit(worker) for _ in range(2)]
            self.assertCountEqual([w.result() for w in workers], [{"state": "new"}, None])
        self.assertIs(ref.get().get("claimed").tzinfo, timezone.utc)

        @fs.transactional
        def fail(tx):
            tx.update(ref, {"state": "done"})
            tx.set(self.jobs.document("other"), {})
            raise RuntimeError("abort")

        with self.assertRaises(RuntimeError):
            fail(self.db.transaction())
        self.assertEqual(ref.get().get("state"), "queued")
        self.assertFalse(self.jobs.document("other").get().exists)

    def test_query_watch(self):
        for name, rank in (("a", 1), ("b", 2), ("c", 3)):
            self.jobs.document(name).set({"state": "new", "rank": rank})
        events = queue.Queue()

        def changed(docs, changes, read_time):
            events.put(([d.id for d in docs], [(c.type.name, c.document.id) for c in changes], read_time))

        def check(ids, expected):
            actual, changes, at = events.get(timeout=8)
            self.assertEqual(actual, ids)
            self.assertCountEqual(changes, expected)
            self.assertIs(at.tzinfo, timezone.utc)

        query = self.jobs.where("state", "==", "new").order_by("rank").limit(2)
        watch = query.on_snapshot(changed)
        self.addCleanup(watch.unsubscribe)
        check(["a", "b"], [("ADDED", "a"), ("ADDED", "b")])
        self.jobs.document("b").update({"rank": 0})
        check(["b", "a"], [("MODIFIED", "b")])
        self.jobs.document("a").update({"state": "done"})
        check(["b", "c"], [("REMOVED", "a"), ("ADDED", "c")])
        self.jobs.document("b").delete()
        check(["c"], [("REMOVED", "b")])
        watch.unsubscribe()
        self.jobs.document("c").delete()
        with self.assertRaises(queue.Empty):
            events.get(timeout=0.6)

    def test_cross_process_document_watch(self):
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe()
        process = ctx.Process(target=_watch_process, args=(child,))
        process.start()
        child.close()

        def check(docs, changes):
            self.assertTrue(parent.poll(15), "watch timed out")
            self.assertEqual(parent.recv(), (docs, changes))

        try:
            check([], [])
            ref = self.jobs.document("shared")
            ref.set({"n": 1})
            check([{"n": 1}], ["ADDED"])
            ref.update({"n": fs.Increment(1)})
            check([{"n": 2}], ["MODIFIED"])
            ref.delete()
            check([], ["REMOVED"])
        finally:
            parent.close()
            process.join(10)
            if process.is_alive():
                process.terminate()
                process.join()
        self.assertEqual(process.exitcode, 0)


if __name__ == "__main__":
    unittest.main()
