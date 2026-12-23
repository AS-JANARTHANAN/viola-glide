"""Values survive the store as they were: times, nested maps, and names that begin with a dollar sign."""
import unittest

import testkit
from datetime import datetime, timedelta, timezone

from store import firestore


class Values(unittest.TestCase):
    def setUp(self):
        self.doc = testkit.account().collection("values").document("a")
        self.doc.delete()

    def test_round_trip(self):
        data = {"at": datetime(2026, 3, 1, tzinfo=timezone.utc), "$ts": "not a time", "$$x": 1, "தமிழ்": ["ஒன்று", None, True, 1.5], "in": {"$ts": 3}}
        self.doc.set(data)
        self.assertEqual(self.doc.get().to_dict(), data)

    def test_a_time_from_another_zone_is_the_same_moment(self):
        there = datetime(2026, 3, 1, 5, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        self.doc.set({"at": there})
        self.assertEqual(self.doc.get().get("at"), datetime(2026, 3, 1, tzinfo=timezone.utc))

    def test_what_is_read_can_be_changed_freely(self):
        self.doc.set({"list": [1]})
        snap = self.doc.get()
        snap.to_dict()["list"].append(2)
        snap.get("list").append(3)
        self.assertEqual(snap.get("list"), [1])

    def test_a_field_that_is_not_there(self):
        self.doc.set({"a": {"b": None}})
        self.assertIsNone(self.doc.get().get("a.b"))
        with self.assertRaises(KeyError):
            self.doc.get().get("a.c")

    def test_times_of_making_and_changing(self):
        self.doc.set({"n": 1})
        first = self.doc.get()
        self.doc.update({"n": firestore.Increment(2)})
        second = self.doc.get()
        self.assertEqual(second.create_time, first.create_time)
        self.assertGreaterEqual(second.update_time, first.update_time)
        self.assertEqual(second.get("n"), 3)


if __name__ == "__main__":
    unittest.main()
