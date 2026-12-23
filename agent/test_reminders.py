"""Reminders: set, listed in order, cancelled, and never set in the past or twice."""
import unittest
from unittest import mock

import testkit
from datetime import datetime, timedelta

import tools

NOW = datetime(2026, 3, 10, 9, 0, tzinfo=tools.IST)


@mock.patch.object(tools, "now", lambda: NOW)
class Reminders(unittest.TestCase):
    def setUp(self):
        testkit.wipe("reminders")

    def at(self, hours):
        return (NOW + timedelta(hours=hours)).isoformat()

    def test_set_and_listed_soonest_first(self):
        tools.add_reminder(self.at(5), "call the shop")
        tools.add_reminder(self.at(2), "send the file")
        listed = tools.list_reminders()
        self.assertLess(listed.index("send the file"), listed.index("call the shop"))
        self.assertIn("11:00 AM", listed)

    def test_the_past_is_refused(self):
        self.assertIn("already past", tools.add_reminder(self.at(-1), "too late"))
        self.assertEqual(tools.list_reminders(), "No upcoming reminders.")

    def test_a_time_that_is_no_time(self):
        self.assertIn("Invalid time", tools.add_reminder("tomorrow", "x"))

    def test_time_without_a_zone_means_india(self):
        self.assertIn("06:00 PM", tools.add_reminder("2026-03-10T18:00:00", "tea"))

    def test_the_same_one_is_not_set_twice(self):
        tools.add_reminder(self.at(1), "stand up")
        self.assertIn("Already set", tools.add_reminder(self.at(1), "stand up"))
        self.assertEqual(len(tools.reminders_all()), 1)

    def test_cancel(self):
        tools.add_reminder(self.at(1), "stand up")
        rid = tools.reminders_all()[0]["id"]
        self.assertEqual(tools.cancel_reminder(rid), "Cancelled: stand up.")
        self.assertIn("No pending reminder", tools.cancel_reminder(rid))
        self.assertEqual(tools.list_reminders(), "No upcoming reminders.")


if __name__ == "__main__":
    unittest.main()
