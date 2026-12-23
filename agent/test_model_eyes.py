"""Which models can be shown a picture, and which point on a grid instead of in pixels."""
import unittest
from unittest import mock

import testkit
import brains


class Eyes(unittest.TestCase):
    def test_blind_ones(self):
        self.assertFalse(brains.sees("groq:openai/gpt-oss-120b"))
        for spec in ("gemini:gemini-3.5-flash-lite", "groq:qwen/qwen3.8-27b", "anthropic:claude-haiku-5-5", "openai:gpt-6-luna"):
            self.assertTrue(brains.sees(spec), spec)

    def test_grid(self):
        self.assertTrue(brains.grid("gemini:gemini-3.8-flash"))
        self.assertTrue(brains.grid("groq:qwen/qwen3.8-27b"))
        self.assertFalse(brains.grid("openai:gpt-6-luna"))
        with mock.patch.dict(brains._instead, {"openrouter:x": "google/gemma-5"}):
            self.assertTrue(brains.grid("openrouter:x"))

    def test_the_size_of_a_picture(self):
        from PIL import Image

        self.assertEqual(brains.size_of(brains.picture(Image.new("RGBA", (120, 45)))), (120, 45))

    def test_every_listed_provider_has_eyes_somewhere(self):
        for p in ("openai", "anthropic", "gemini", "openrouter", "groq"):
            self.assertTrue(any(brains.sees(f"{p}:{m}") for tier in brains.MODELS[p].values() for m in tier), p)


if __name__ == "__main__":
    unittest.main()
