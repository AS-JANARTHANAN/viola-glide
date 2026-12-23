"""Offline transport checks. Only ephemeral loopback sockets and fake Firestore."""

import os
import secrets
import threading
import unittest
from queue import Queue
from types import SimpleNamespace
from unittest.mock import Mock, patch

from . import lan, open_sync
from .base import NoSync
from .firestore_store import FirestoreSync

WAIT = 6


class LanTests(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, {
            "VIOLA_SYNC_SECRET": secrets.token_hex(32),
            "VIOLA_SYNC_BIND": "",
        })
        settings.start()
        self.addCleanup(settings.stop)
        os.environ.pop("VIOLA_SYNC", None)
        self.server = open_sync(port=0)
        self.addCleanup(self.server.close)
        self.assertEqual(self.server.bind, lan.LOOPBACK)
        self.assertGreater(self.server.port, 0)

    def client(self):
        client = open_sync("lan", host=lan.LOOPBACK, port=self.server.port)
        self.addCleanup(client.close)
        self.assertTrue(client.connected.wait(WAIT))
        return client

    def test_two_devices_exchange_all_kinds(self):
        left, right = self.client(), self.client()
        examples = {
            "cmd": {"session": "active", "action": "read", "fid": 3},
            "state": {"device": "phone", "cmd_id": "read", "state": "ready"},
            "job": {"device": "laptop", "action": "projects", "args": {}, "state": "queued"},
            "ctx": {"session": "active", "text": "Open window", "shot": None},
        }
        for kind, fields in examples.items():
            with self.subTest(kind=kind):
                for sender, receiver in ((left, right), (right, left)):
                    inbox = Queue()
                    stop = receiver.listen(kind, inbox.put)
                    ident = sender.send(kind, fields)
                    self.assertTrue(ident)
                    self.assertNotIn("id", fields)
                    self.assertEqual(inbox.get(timeout=WAIT), {**fields, "id": ident})
                    stop()

    def test_addressed_frames_do_not_leak_to_listeners_or_snapshots(self):
        left, right, other = self.client(), self.client(), self.client()
        inbox, bystander, local = Queue(), Queue(), Queue()
        right.listen("state", inbox.put)
        other.listen("state", bystander.put)
        self.server.listen("state", local.put)
        first = self.server.send("state", {"to_client": right.client_id, "device": "private"})
        second = left.send("state", {"to_client": right.client_id})
        self.assertEqual(inbox.get(timeout=WAIT)["id"], first)
        self.assertEqual(inbox.get(timeout=WAIT)["id"], second)
        self.server.send("state", {"to_client": "unknown"})
        late = self.client()
        joined = Queue()
        late.listen("state", joined.put)
        marker = left.send("state", {"state": "public"})
        for received in (inbox, bystander, local, joined):
            self.assertEqual(received.get(timeout=WAIT)["id"], marker)
        for peer in (self.server, other, late):
            self.assertIsNone(peer.get_state("private"))

    def test_wrong_secret_refused_before_delivery(self):
        received = Queue()
        self.server.listen("cmd", received.put)
        with patch.dict(os.environ, VIOLA_SYNC_SECRET=secrets.token_hex(32)):
            bad = lan.Client(port=self.server.port)
            self.addCleanup(bad.close)
            bad.send("cmd", {"action": "read"})
            self.assertTrue(bad.rejected.wait(WAIT))
            self.assertFalse(bad.connected.is_set())
            self.assertTrue(received.empty())
        self.client()

    def test_bad_server_proof_keeps_queue_private(self):
        received = Queue()
        self.server.listen("cmd", received.put)
        read = lan._read

        def wrong_welcome(ws):
            data = read(ws)
            if data.get("t") == "welcome":
                data["proof"] = ""
            return data

        with patch.object(lan, "_read", wrong_welcome):
            client = lan.Client(port=self.server.port)
            self.addCleanup(client.close)
            client.send("cmd", {"action": "read"})
            self.assertTrue(client.rejected.wait(WAIT))
            self.assertFalse(client.connected.is_set())
            self.assertTrue(received.empty())

    def test_repeated_id_and_unsubscribe(self):
        sender, receiver = self.client(), self.client()
        first, second = Queue(), Queue()
        stop = receiver.listen("cmd", first.put)
        receiver.listen("cmd", second.put)
        msg = {"id": "same", "action": "read"}
        self.assertEqual(sender.send("cmd", msg), "same")
        self.assertEqual(first.get(timeout=WAIT), msg)
        self.assertEqual(second.get(timeout=WAIT), msg)
        stop()
        stop()
        sender.send("cmd", msg)
        sender.send("cmd", {"id": "marker"})
        self.assertEqual(second.get(timeout=WAIT)["id"], "marker")
        self.assertTrue(first.empty())

    def test_retry_after_lost_ack_runs_once(self):
        sender = self.client()
        inbox, release = Queue(), threading.Event()
        self.addCleanup(release.set)

        def on_cmd(msg):
            inbox.put(msg["id"])
            if msg["id"] == "first":
                release.wait(WAIT)  # prevent the ack until the first socket is gone

        self.server.listen("cmd", on_cmd)
        sender.send("cmd", {"id": "first"})
        self.assertEqual(inbox.get(timeout=WAIT), "first")
        sender._hub.ws.close()
        release.set()
        sender.send("cmd", {"id": "next"})
        self.assertEqual(inbox.get(timeout=WAIT), "next")

    def test_queue_both_ways_during_disconnect(self):
        left, right = self.client(), self.client()
        commands, jobs, other_jobs = Queue(), Queue(), Queue()
        right.listen("cmd", commands.put)
        left.listen("job", jobs.put)
        right.listen("job", other_jobs.put)
        retry, resume = threading.Event(), threading.Event()
        connect = lan.connect

        def reconnect(*args, **kwargs):
            retry.set()
            if not resume.wait(WAIT):
                raise TimeoutError()
            return connect(*args, **kwargs)

        with patch.object(lan, "connect", reconnect):
            left._hub.ws.close()
            try:
                self.assertTrue(retry.wait(WAIT))
                self.assertFalse(left.connected.is_set())
                # An extended client outage must not evict its own outbox.
                with left._lock:
                    left._hub.down_since -= 600
                fields = {"action": "read", "args": [1]}
                ident = left.send("cmd", fields)
                fields["args"].append(2)
                private = self.server.send("job", {"to_client": left.client_id})
                job = self.server.send("job", {"state": "queued"})
            finally:
                resume.set()
            self.assertTrue(left.connected.wait(WAIT))
            self.assertEqual(commands.get(timeout=WAIT), {"id": ident, "action": "read", "args": [1]})
            self.assertEqual(jobs.get(timeout=WAIT)["id"], private)
            self.assertEqual(jobs.get(timeout=WAIT)["id"], job)
            self.assertEqual(other_jobs.get(timeout=WAIT)["id"], job)

    def test_device_snapshot_on_join_and_update(self):
        self.assertIsNone(self.server.get_state("phone"))
        self.server.put_state("phone", {"state": "starting"})
        device = self.client()
        marker = threading.Event()
        device.listen("job", lambda _: marker.set())
        self.server.send("job", {"state": "queued"})
        self.assertTrue(marker.wait(WAIT))
        self.assertEqual(device.get_state("phone")["state"], "starting")
        changes = Queue()
        self.server.listen("state", changes.put)
        device.put_state("phone", {"state": "ready"})
        snapshot = changes.get(timeout=WAIT)
        self.assertEqual(snapshot["device"], "phone")
        self.assertEqual(self.server.get_state("phone"), snapshot)
        device.get_state("phone").clear()
        self.assertEqual(device.get_state("phone")["state"], "ready")


class StoreTests(unittest.TestCase):
    def test_selection_and_disabled_mode(self):
        with patch.dict(os.environ, VIOLA_SYNC="none"):
            disabled = open_sync()
            self.assertIsInstance(disabled, NoSync)
            self.assertIsInstance(open_sync("firestore"), FirestoreSync)
            disabled.put_state("phone", {})
            self.assertIsNone(disabled.get_state("phone"))
            with self.assertRaises(ValueError):
                disabled.send("other", {})
            with self.assertRaises(ValueError):
                open_sync("other")
        with patch.dict(os.environ, VIOLA_SYNC_SECRET="", LIVEKIT_API_SECRET=""):
            with self.assertRaises(RuntimeError):
                open_sync("lan", port=0)

    def test_firestore_events_and_snapshot_without_sdk(self):
        db, root, sdk = Mock(), Mock(), Mock()
        writer, reader = FirestoreSync(), FirestoreSync()
        self.addCleanup(reader.close)
        self.addCleanup(writer.close)
        writer._backend = reader._backend = (db, root, sdk, FileExistsError)
        received = []
        stop = reader.listen("state", received.append)
        watch = root.collection.return_value.where.return_value.on_snapshot
        changed = watch.call_args.args[0]
        sdk.FieldFilter.assert_called_once_with("sent", ">", root.get.return_value.read_time)

        writer.put_state("phone", {"state": "ready"})
        batch = db.batch.return_value
        batch.commit.assert_called_once_with()
        event = batch.create.call_args.args[1]
        snapshot = batch.set.call_args.args[1]
        doc = Mock()
        doc.to_dict.return_value = event
        added = SimpleNamespace(type=SimpleNamespace(name="ADDED"), document=doc)
        changed([], [added, added], None)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["state"], "ready")
        ref = root.collection.return_value.document.return_value
        ref.get.return_value.to_dict.return_value = snapshot
        self.assertEqual(reader.get_state("phone"), received[0])
        batch.commit.side_effect = FileExistsError
        writer.send("state", received[0])
        stop()
        watch.return_value.unsubscribe.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()


class SeenLimitTests(unittest.TestCase):
    def test_old_ids_are_forgotten(self):
        from agent.sync import base
        sync = base.NoSync()
        old, base.SEEN_LIMIT = base.SEEN_LIMIT, 3
        try:
            self.assertTrue(all(sync._claim(i) for i in "abcd"))
            self.assertFalse(sync._claim("d"))
            self.assertTrue(sync._claim("a"))  # forgotten after 3 newer ids
            self.assertLessEqual(len(sync._seen), 3)
        finally:
            base.SEEN_LIMIT = old
