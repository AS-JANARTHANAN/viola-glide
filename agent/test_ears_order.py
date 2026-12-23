"""Who writes speech down: the providers with a key, in order; one at its limit is skipped."""
import unittest
from unittest import mock

import testkit
import httpx

import brains
import oai_tools


def groq(text):
    return httpx.Response(200, json={"text": text, "language": "english", "segments": [{"avg_logprob": -0.1, "no_speech_prob": 0}]})


class Ears(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(brains, "tiers", lambda: {"groq": "free", "gemini": "free"}), mock.patch.dict(brains._cool, clear=True), mock.patch.object(oai_tools, "key", lambda p: "k")):
            p.start()
            self.addCleanup(p.stop)

    def hear(self, *answers):
        todo = iter(answers)
        self.asked = []
        with mock.patch.object(brains, "_hear", side_effect=lambda spec, *a: self.asked.append(spec) or next(todo)):
            return brains.hear(b"wav")

    def test_order(self):
        self.assertTrue(brains.ears()[0].startswith("groq:"))
        self.assertTrue(brains.ears()[-1].startswith("gemini:"))
        self.assertEqual(self.hear(groq("Open Edits")), "Open Edits")

    def test_the_next_at_a_limit_and_later_not_asked(self):
        full = httpx.Response(429, text="try again in 90s")
        gemini = httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "00:00 play"}]}}]})
        self.assertEqual(self.hear(full, full, gemini), "play")
        self.assertEqual(self.hear(gemini), "play")
        self.assertTrue(self.asked[0].startswith("gemini"))

    def test_nobody_can_listen(self):
        with mock.patch.object(brains, "tiers", lambda: {"anthropic": "paid"}), self.assertRaisesRegex(brains.Refused, "no key that can listen"):
            brains.hear(b"wav")
        for spec in brains.ears():
            brains._cool[spec] = 9e12
        with self.assertRaisesRegex(brains.Refused, "limit is used up"):
            brains.hear(b"wav")

    def test_the_hint_read_back_is_noise(self):
        self.assertEqual(self.hear(groq(brains._NAMES)), "")


if __name__ == "__main__":
    unittest.main()
