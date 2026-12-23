"""Exercise the command adapters over loopback without Windows, Firebase or a phone."""

import os
import secrets
import unittest
from queue import Queue
from unittest.mock import patch

from . import sync_paths as paths
from .sync import lan, open_sync

WAIT = 6


class ModeTests(unittest.TestCase):
    def test_only_explicit_sync_opens_a_transport(self):
        with patch.dict(os.environ), patch.object(paths, "_endpoint", None), \
                patch.object(paths, "open_sync") as factory, patch.object(paths.atexit, "register"):
            os.environ.pop("VIOLA_SYNC", None)
            self.assertFalse(paths.enabled())
            os.environ["VIOLA_SYNC"] = "legacy"
            self.assertFalse(paths.enabled())
            factory.assert_not_called()
            os.environ["VIOLA_SYNC"] = "lan"
            self.assertTrue(paths.enabled())
            hub = paths.endpoint(hub=True)
            self.assertIs(paths.endpoint(), hub)
            factory.assert_called_once_with(host=None)
            os.environ["VIOLA_SYNC"] = "firestore"
            self.assertTrue(paths.enabled())


class Desktop:
    """Fake the Windows worker only. Record every dispatch, even a duplicate."""

    def __init__(self, sid, post):
        self.sid, self.post = sid, post
        self.ended = False
        self.actions = []
        self.ran = {}

    def take(self, cmd):
        self.actions.append(cmd)
        self.ended = cmd["action"] == "end"
        out = {"session": self.sid, "cmd_id": cmd["id"], "ok": True,
               "state": "ended" if self.ended else "running", "screen": "Next frame",
               "captured": len(self.actions) + 1, "fid": len(self.actions) + 1}
        self.ran[cmd["id"]] = out
        self.post({"t": "state", **out})

    def context(self):
        return {"session": self.sid, "app": "editor", "screen": "Current window"}


class PathsTests(unittest.TestCase):
    def setUp(self):
        config = patch.dict(os.environ, VIOLA_SYNC_SECRET=secrets.token_hex(32))
        config.start()
        self.addCleanup(config.stop)
        self.hub = open_sync("lan", bind=lan.LOOPBACK, port=0)
        self.addCleanup(self.hub.close)
        self.laptop, self.phone = self.client(), self.client()
        self.live = None
        self.helper = paths.Laptop(self.laptop, lambda: self.live, self.begin)
        self.addCleanup(self.helper.close)
        self.states = Queue()
        self.screen = paths.Screen(self.hub, "laptop", "active", self.states.put)
        self.addCleanup(self.screen.close)
        self.screen.start("laptop", {})
        ready = self.states.get(timeout=WAIT)
        self.assertEqual(ready["state"], "ready")
        self.assertEqual(ready["cmd_id"], self.screen.start_id)

    def client(self):
        client = open_sync("lan", host=lan.LOOPBACK, port=self.hub.port)
        self.addCleanup(client.close)
        self.assertTrue(client.connected.wait(WAIT))
        return client

    def begin(self, cmd):
        self.live = Desktop(cmd["session"], self.helper.send)
        self.helper.send({"t": "state", "session": self.live.sid, "cmd_id": cmd["id"],
                          "state": "ready", "fid": 1, "captured": 1})

    def test_step_retry_and_stop(self):
        step = {"action": "tap", "id": "step", "fid": 1, "note": "Opening"}
        cid = self.screen.send(step)
        result = self.states.get(timeout=WAIT)
        self.assertEqual((result["cmd_id"], result["fid"], result["screen"]), (cid, 2, "Next frame"))
        self.assertEqual((result["device"], result["channel"]), ("laptop:screen", "screen"))
        self.assertEqual(self.live.actions[0]["fid"], 1)
        self.assertEqual(self.live.actions[0]["note"], "Opening")
        self.screen.send(step)
        self.screen.send({"action": "retry", "retry_id": cid})
        cached = self.states.get(timeout=WAIT)
        self.assertNotEqual(cached["id"], result["id"])
        self.assertEqual(cached["cmd_id"], cid)
        self.assertEqual(cached["fid"], result["fid"])
        stop = self.screen.send({"action": "end"})
        ended = self.states.get(timeout=WAIT)
        self.assertEqual((ended["state"], ended["cmd_id"]), ("ended", stop))
        self.assertTrue(self.live.ended)
        self.assertTrue(self.screen.ended)
        self.assertEqual([a["action"] for a in self.live.actions], ["tap", "end"])

    def test_phone_device_reply_and_broadcast_filter(self):
        seen = Queue()
        self.laptop.listen("cmd", seen.put)

        def answer(cmd):
            reply = {"device": "selected:device", "channel": "device", "cmd_id": cmd["id"], "state": "done"}
            self.phone.send("state", {**reply, "cmd_id": "unknown"})
            self.phone.send("state", {**reply, "device": "other:device"})
            self.phone.send("state", {**reply, "channel": "screen"})
            self.phone.send("state", {**reply, "state": "prompting"})
            self.phone.send("state", {**reply, "verified": True})

        paths.listen_commands(self.phone, "selected", "device", answer)
        device = paths.Device(self.hub, "selected")
        result = device.request({"action": "fingerprint"}, WAIT)
        cmd = seen.get(timeout=WAIT)
        self.assertEqual((cmd["device"], cmd["channel"], cmd["action"]), ("selected", "device", "fingerprint"))
        self.assertEqual(result["cmd_id"], cmd["id"])
        self.assertIs(result["verified"], True)
        self.assertAlmostEqual(cmd["expires"] - cmd["at"], WAIT)
        self.assertIsNone(self.hub.get_state("selected"))
        self.assertEqual(self.live.actions, [])

    def test_phone_failure_and_timeout(self):
        device = paths.Device(self.hub, "phone")
        stop = paths.listen_commands(self.phone, "phone", "device", lambda cmd: self.phone.send(
            "state", {"device": "phone:device", "channel": "device", "cmd_id": cmd["id"],
                      "state": "failed", "error": "Refused"}))
        result = device.request({"action": "open_app"}, WAIT)
        self.assertEqual(result["error"], "Refused")
        stop()
        self.assertIsNone(device.request({"action": "fingerprint"}, 0.05))

    def test_screen_requires_device_session_and_unexpired_work(self):
        seen = Queue()
        self.laptop.listen("cmd", seen.put)
        cmd = {"device": "laptop", "channel": "screen", "session": "active", "action": "tap"}
        self.hub.send("cmd", {**cmd, "device": "phone"})
        self.hub.send("cmd", {**cmd, "session": "old"})
        self.hub.send("cmd", {**cmd, "channel": "device"})
        self.hub.send("cmd", {**cmd, "expires": 1})
        # The valid read is a barrier for all earlier frames on this socket and worker.
        cid = self.screen.send({"action": "read"})
        self.assertEqual(seen.get(timeout=WAIT)["device"], "phone")
        self.assertEqual(self.states.get(timeout=WAIT)["cmd_id"], cid)
        self.assertEqual([c["id"] for c in self.live.actions], [cid])

    def test_unknown_reply_wrong_session_and_stale_capture(self):
        cid = self.screen.send({"action": "read"})
        first = self.states.get(timeout=WAIT)
        data = {"device": "laptop:screen", "channel": "screen", "cmd_id": cid,
                "session": "active", "state": "running", "captured": 3}
        self.laptop.send("state", {**data, "cmd_id": "unknown", "state": "ended"})
        self.laptop.send("state", {**data, "session": "old"})
        self.laptop.send("state", {**data, "device": "phone:screen"})
        self.laptop.send("state", {**data, "captured": 1})
        self.laptop.send("state", {**data, "late": True, "shot": "picture"})
        second = self.states.get(timeout=WAIT)
        self.assertEqual(second.get("shot"), "picture")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.screen.context(WAIT)["screen"], "Current window")

    def test_activity_keeps_the_frame_and_survives_a_cached_reply(self):
        cid = self.screen.send({"action": "read"})
        first = self.states.get(timeout=WAIT)
        self.helper.send({"t": "state", "session": "active", "cmd_id": cid, "partial": True,
                          "user_seq": 1, "user_activity": "Typing"})
        notice = self.states.get(timeout=WAIT)
        self.assertTrue(notice["partial"])
        self.assertEqual(self.hub.get_state("laptop:screen")["screen"], first["screen"])
        self.screen.send({"action": "retry", "retry_id": cid})
        self.assertEqual(self.states.get(timeout=WAIT)["user_seq"], 1)

    def test_phone_screen_start_and_step_use_different_addresses(self):
        states = Queue()
        phone = paths.Screen(self.hub, "phone", "mobile", states.put)
        self.addCleanup(phone.close)

        def reply(cmd):
            state = "ready" if cmd["action"] == "screen_start" else "running"
            self.phone.send("state", {"device": "phone:screen", "channel": "screen", "session": cmd["session"],
                                      "cmd_id": cmd["id"], "state": state})

        paths.listen_commands(self.phone, "selected", "device", reply)
        paths.listen_commands(self.phone, "phone", "screen", reply, lambda: "mobile")
        phone.start("selected", {})
        self.assertEqual(states.get(timeout=WAIT)["state"], "ready")
        cid = phone.send({"action": "read"})
        self.assertEqual(states.get(timeout=WAIT)["cmd_id"], cid)
        self.assertEqual(self.live.actions, [])
