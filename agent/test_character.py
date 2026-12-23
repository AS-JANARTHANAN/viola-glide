"""How Viola speaks: one greeting for the time of day, one set of rules for each place it speaks in."""
import unittest
from unittest import mock

import testkit
from datetime import datetime

import persona
import tools


def at(hour):
    return mock.patch.object(tools, "now", lambda: datetime(2026, 3, 10, hour, 0, tzinfo=tools.IST))


class Character(unittest.TestCase):
    def test_the_greeting_follows_the_clock(self):
        said = []
        for hour in (8, 14, 19):
            with at(hour):
                said.append(tools.greeting())
        self.assertEqual(len(set(said)), 3)

    def test_each_place_has_its_own_rule(self):
        with at(9):
            rules = {w: tools.character(w) for w in ("call", "chat", "assistant", "update")}
            self.assertEqual(len(set(rules.values())), 4)
            for text in rules.values():
                self.assertIn(tools.greeting(), text)
                self.assertIn("Claim success only when a tool confirms it", text)
        with self.assertRaises(KeyError):
            tools.character("somewhere")

    def test_softer_late_at_night(self):
        with at(23):
            self.assertIn("this late", tools.character("chat"))
        with at(12):
            self.assertNotIn("this late", tools.character("chat"))


if __name__ == "__main__":
    unittest.main()
