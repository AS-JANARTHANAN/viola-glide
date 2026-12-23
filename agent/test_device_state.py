"""What a silent device is most likely doing: asleep, switched off, saving battery, or simply gone."""
import unittest

import testkit
from datetime import datetime, timedelta, timezone

import devices

NOW = datetime.now(timezone.utc)
LONG_AGO = NOW - timedelta(hours=3)


def state(kind, **doc):
    return devices.snapshot(kind, doc)


class State(unittest.TestCase):
    def test_heard_just_now(self):
        d = state("laptop", last_seen=NOW, state="on")
        self.assertTrue(d["reachable"])
        self.assertEqual(d["effective"], "on")

    def test_it_said_good_night(self):
        for word, said in (("sleeping", "sleeping since"), ("off", "shut down since")):
            d = state("laptop", last_seen=NOW, state=word)
            self.assertFalse(d["reachable"], word)
            self.assertTrue(d["effective"].startswith(said), d["effective"])

    def test_a_quiet_phone_is_saving_battery_but_a_quiet_laptop_is_gone(self):
        self.assertIn("battery saving", state("phone", last_seen=LONG_AGO, state="idle")["effective"])
        self.assertIn("unreachable", state("laptop", last_seen=LONG_AGO, state="idle")["effective"])

    def test_a_phone_that_was_offline_is_gone(self):
        d = state("phone", last_seen=LONG_AGO, state="idle", network={"quality": "offline"})
        self.assertIn("unreachable", d["effective"])

    def test_never_heard(self):
        self.assertEqual(state("phone")["effective"], "unknown (never reported)")

    def test_two_missed_heartbeats_are_forgiven_three_are_not(self):
        beat = devices.HEARTBEAT_SECONDS
        self.assertTrue(state("laptop", last_seen=NOW - timedelta(seconds=beat * 2))["reachable"])
        self.assertFalse(state("laptop", last_seen=NOW - timedelta(seconds=beat * 3))["reachable"])


if __name__ == "__main__":
    unittest.main()
