"""Which device "my phone" and "my laptop" mean: the chosen one, else the one last in the hand."""
import unittest

import testkit
from datetime import datetime, timedelta, timezone

import devices

NOW = datetime.now(timezone.utc)


def device(name, **fields):
    testkit.account().collection("devices").document(name).set(fields)


class Choice(unittest.TestCase):
    def setUp(self):
        testkit.wipe("devices", "config")

    def test_the_one_last_in_the_hand_wins_over_the_one_that_just_reported(self):
        device("old", kind="phone", last_active=NOW - timedelta(days=9), last_seen=NOW)
        device("new", kind="phone", last_active=NOW - timedelta(minutes=5), last_seen=NOW - timedelta(minutes=1))
        self.assertEqual(devices._pick("phone")[0], "new")

    def test_the_chosen_phone_wins(self):
        device("a", kind="phone", last_active=NOW)
        device("b", kind="phone", last_active=NOW - timedelta(days=1))
        testkit.account().collection("config").document("devices").set({"primary_phone": "b"})
        self.assertEqual(devices._pick("phone")[0], "b")

    def test_a_removed_choice_is_not_used(self):
        device("a", kind="phone", last_active=NOW)
        device("b", kind="phone", removed=True)
        testkit.account().collection("config").document("devices").set({"primary_phone": "b"})
        self.assertEqual(devices._pick("phone")[0], "a")

    def test_kinds_are_not_mixed_and_nothing_is_nothing(self):
        device("pc", kind="laptop", last_seen=NOW)
        self.assertEqual(devices._pick("laptop")[0], "pc")
        self.assertEqual(devices._pick("phone"), ("", {}))

    def test_old_records_are_named_after_their_kind(self):
        device("laptop", last_seen=NOW)
        device("xyz", last_seen=NOW)
        self.assertEqual({i: d["kind"] for i, d in devices._all().items()}, {"laptop": "laptop", "xyz": "phone"})


if __name__ == "__main__":
    unittest.main()
