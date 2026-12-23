""""Any model that answers": blind ones are skipped for pictures, resting ones always, and the reason is told."""
import unittest
from unittest import mock

import testkit
import brains


class AskAny(unittest.TestCase):
    def go(self, answers, specs=("a:1", "b:2"), shots=()):
        self.asked = []

        def ask(spec, *a, **k):
            self.asked.append(spec)
            if isinstance(answers[spec], Exception):
                raise answers[spec]
            return answers[spec]
        with mock.patch.object(brains, "ask", ask):
            return brains.ask_any(list(specs), "s", "u", shots, log=lambda x: None)

    def test_the_next_one(self):
        self.assertEqual(self.go({"a:1": brains.Refused("503"), "b:2": "hi"}), ("hi", "b:2"))
        self.assertEqual(self.go({"a:1": "", "b:2": "hi"}), ("hi", "b:2"))

    def test_no_picture_for_the_blind(self):
        self.go({"groq:gpt-oss-120b": "x", "b:2": "hi"}, ("groq:gpt-oss-120b", "b:2"), ["PIC"])
        self.assertEqual(self.asked, ["b:2"])

    def test_resting_ones_are_left_alone(self):
        with mock.patch.dict(brains._cool, {"a:1": 9e12}):
            self.go({"b:2": "hi"})
        self.assertEqual(self.asked, ["b:2"])

    def test_none(self):
        with self.assertRaisesRegex(brains.Refused, "b:2: 401"):
            self.go({"a:1": brains.Refused("503"), "b:2": brains.Refused("401")})
        with self.assertRaisesRegex(brains.Refused, "no key"):
            self.go({}, specs=())


if __name__ == "__main__":
    unittest.main()
