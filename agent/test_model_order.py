"""Which model is asked first: the user's own, then paid, then free; small tasks go to Gemini and Groq."""
import unittest
from unittest import mock

import testkit
import os

import brains
import own_server


class Order(unittest.TestCase):
    def chain(self, have, tier="fast", big=True, mine=(), **env):
        with mock.patch.object(brains, "tiers", lambda: dict(have)), mock.patch.object(brains, "_mine", lambda e: list(mine)), mock.patch.dict(os.environ, env):
            return [x.partition(":")[0] for x in brains.chain(tier, big)]

    def firsts(self, *a, **k):
        return list(dict.fromkeys(self.chain(*a, **k)))

    HAVE = {"chatgpt": "paid", "gemini": "free", "groq": "free"}

    def test_big_and_small(self):
        self.assertEqual(self.firsts(self.HAVE), ["chatgpt", "gemini", "groq"])
        self.assertEqual(self.firsts(self.HAVE, big=False), ["gemini", "groq", "chatgpt"])

    def test_claude_was_chosen_for_big_tasks(self):
        self.assertEqual(self.firsts(self.HAVE, VIOLA_BIG="claude"), ["gemini", "groq"])

    def test_the_users_own_first_and_never_twice(self):
        got = self.chain(self.HAVE, mine=["groq:openai/gpt-oss-120b"])
        self.assertEqual(got[0], "groq")
        self.assertEqual(got.count("groq"), len(brains.MODELS["groq"]["fast"]))

    def test_a_paid_gemini_key_has_other_models(self):
        with mock.patch.object(brains, "tiers", lambda: {"gemini": "paid"}):
            self.assertEqual(brains.chain("fast"), [f"gemini:{m}" for m in brains.GEMINI_PAID["fast"]])

    def test_only_what_is_on_this_pc(self):
        with mock.patch.object(brains, "_ollama", lambda: ["llava"]), mock.patch.object(own_server, "models", lambda: ["big"]):
            self.assertEqual(self.chain({"server": "local", "ollama": "local"}), ["server", "ollama"])
        self.assertEqual(self.chain({}), [])


if __name__ == "__main__":
    unittest.main()
