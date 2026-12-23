"""Which keys count as working: checked ones as checked, new ones as usual, bad ones not at all."""
import unittest
from unittest import mock

import testkit
import json
import os

import brains
import chatgpt_plan
import oai_tools
import own_server


class States(unittest.TestCase):
    n = 1000

    def tiers(self, saved, keys):
        States.n += 1
        brains.STATE.write_text(json.dumps(saved), encoding="utf-8")
        os.utime(brains.STATE, (States.n, States.n))
        with mock.patch.object(oai_tools, "key", lambda p: "k" if p in keys else ""), mock.patch.object(chatgpt_plan, "signed_in", lambda: "plan" in keys), \
                mock.patch.object(own_server, "models", lambda: []):
            return brains.tiers()

    def test_states(self):
        self.assertEqual(self.tiers({"gemini": "paid", "groq": "free"}, ["gemini", "groq"]), {"gemini": "paid", "groq": "free"})
        self.assertEqual(self.tiers({"openai": "no_credit", "groq": "invalid"}, ["openai", "groq"]), {})
        self.assertEqual(self.tiers({}, ["openai", "gemini"]), {"openai": "paid", "gemini": "free"})
        self.assertEqual(self.tiers({"gemini": "paid"}, []), {})
        self.assertEqual(self.tiers({"ollama": "local"}, ["plan"]), {"chatgpt": "paid", "ollama": "local"})

    def test_a_broken_file_is_no_crash(self):
        self.tiers({}, [])
        brains.STATE.write_text("{broken", encoding="utf-8")
        os.utime(brains.STATE, (5, 5))
        with mock.patch.object(oai_tools, "key", lambda p: ""), mock.patch.object(chatgpt_plan, "signed_in", lambda: False), mock.patch.object(own_server, "models", lambda: []):
            self.assertEqual(brains.tiers(), {})

    def test_saved_without_the_key_itself(self):
        brains.save_tiers({"gemini": "free"})
        self.assertEqual(json.loads(brains.STATE.read_text(encoding="utf-8")), {"gemini": "free"})

    def test_one_of_the_two_base_keys_is_enough(self):
        for have, gone in (({"gemini": "free"}, []), ({"groq": "free"}, []), ({"chatgpt": "paid"}, ["gemini", "groq"])):
            with mock.patch.object(brains, "tiers", lambda: have):
                self.assertEqual(brains.missing(), gone)


if __name__ == "__main__":
    unittest.main()
