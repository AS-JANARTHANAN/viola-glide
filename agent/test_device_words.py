"""The sentence about a device: name, internet, battery and how long ago it was heard."""
import unittest

import testkit
from datetime import datetime, timedelta, timezone

import devices


class Words(unittest.TestCase):
    def setUp(self):
        testkit.wipe("devices", "config")

    def test_how_long_ago(self):
        now = datetime.now(timezone.utc)
        for seconds, said in ((30, "s ago"), (600, "10 min ago"), (7500, "2 h 5 min ago"), (86400 * 3, "3 days ago")):
            self.assertIn(said, devices._ago(now - timedelta(seconds=seconds)))
        self.assertEqual(devices._ago(None), "never")

    def test_everything_known_is_said(self):
        said = devices.describe("laptop", {
            "kind": "laptop", "name": "Desk PC", "last_seen": datetime.now(timezone.utc), "state": "on", "battery": 41, "charging": True,
            "network": {"quality": "good", "type": "wifi", "latency_ms": 20}, "running_jobs": ["find_files"], "last_event": "woke up"})
        for part in ("Desk PC", "internet good (wifi), 20 ms", "battery 41% charging", "running: find_files", "last event: woke up"):
            self.assertIn(part, said)

    def test_no_internet_or_battery_claims_about_a_device_that_is_gone(self):
        said = devices.describe("phone", {"kind": "phone", "name": "Pixel", "battery": 80, "network": {"quality": "good"},
                                          "last_seen": datetime.now(timezone.utc) - timedelta(days=2)})
        self.assertNotIn("battery 80", said)
        self.assertNotIn("internet good", said)

    def test_none_signed_in(self):
        self.assertEqual(devices.device_status("phone"), "No phone signed in to Viola yet.")
        self.assertEqual(len(devices.device_status().splitlines()), 2)

    def test_other_devices_are_named(self):
        for name in ("one", "two"):
            testkit.account().collection("devices").document(name).set(
                {"kind": "phone", "name": name, "last_seen": datetime.now(timezone.utc)})
        self.assertIn("Other devices on his account", devices.device_status("phone"))


if __name__ == "__main__":
    unittest.main()
