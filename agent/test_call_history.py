"""Recent calls: newest first with their length, filtered by person or kind, and locked without the code."""
import unittest
from unittest import mock

import testkit
import wa_tools as wa

CALLS = [{"at": 1_770_000_000_000, "name": "Asha", "number": "1", "type": "missed"},
         {"at": 1_770_000_100_000, "name": "", "number": "9000000001", "type": "incoming", "seconds": 75}]


class History(unittest.TestCase):
    def ask(self, *answers, **kw):
        with mock.patch.object(wa, "_replies", return_value=iter(answers)) as self.sent:
            return wa.read_call_history(True, **kw)

    def test_locked(self):
        self.assertEqual(wa.read_call_history(False), wa.LOCKED)

    def test_lines(self):
        said = self.ask({"state": "done", "calls": CALLS})
        self.assertIn("Asha: missed", said)
        self.assertIn("9000000001: incoming, 1 min 15 s", said)

    def test_filters_ask_for_more_from_the_phone(self):
        said = self.ask({"state": "done", "calls": CALLS}, only="missed")
        self.assertEqual(said.count("\n"), 0)
        self.assertEqual(self.sent.call_args[0][0]["limit"], 100)
        self.assertIn("No missed calls with Ravi", self.ask({"state": "done", "calls": CALLS}, who="Ravi", only="missed"))

    def test_problems(self):
        self.assertIn("not allowed", self.ask({"state": "failed", "error": "not allowed"}))
        self.assertIn("didn't respond", self.ask({}))


if __name__ == "__main__":
    unittest.main()
