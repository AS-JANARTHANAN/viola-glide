"""What a set of keys gives: pictures with every step, only when needed, or words alone."""
import unittest

import testkit
from types import SimpleNamespace as N

import brains
import modes


def choose(**states):
    return modes.choose([N(provider=p, state=s) for p, s in states.items()])


class Plan(unittest.TestCase):
    def test_modes(self):
        for keys, mode, frames in (({"openai": "paid"}, "paid", "every_step"), ({"gemini": "free"}, "free", "when_needed"),
                                   ({"openai": "no_credit", "gemini": "free"}, "free", "when_needed"), ({"ollama": "local"}, "offline", "text_only"),
                                   ({"openai": "invalid"}, "none", "text_only"), ({}, "none", "text_only")):
            got = choose(**keys)
            self.assertEqual((got.mode, got.frames), (mode, frames), keys)

    def test_paid_before_free(self):
        self.assertEqual(choose(gemini="free", anthropic="paid").planner, "anthropic:" + brains.MODELS["anthropic"]["fast"][0])

    def test_there_is_always_advice_when_something_is_missing(self):
        self.assertIn("Add a working key", choose().advice[0])
        self.assertIn("both Gemini and Groq", choose(gemini="free").advice[0])
        self.assertEqual(choose(openai="paid").advice, [])

    def test_the_users_own_choice_wins(self):
        self.assertEqual(modes.choose([], {"planner": "mine:x"}).planner, "mine:x")


if __name__ == "__main__":
    unittest.main()
