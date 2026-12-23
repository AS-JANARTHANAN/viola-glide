"""The words in an answer, whatever provider wrote it, and never a model's private thoughts."""
import unittest

import testkit
import brains


class Shapes(unittest.TestCase):
    def test_each_provider(self):
        self.assertEqual(brains._said("gemini", {"candidates": [{"content": {"parts": [{"text": "hm", "thought": True}, {"text": "a"}, {"text": "b"}]}}]}), "ab")
        self.assertEqual(brains._said("anthropic", {"content": [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": "a"}]}), "a")
        self.assertEqual(brains._said("groq", {"choices": [{"message": {"content": "a"}}]}), "a")

    def test_an_empty_answer_is_no_crash(self):
        for provider, data in (("gemini", {}), ("gemini", {"candidates": [{}]}), ("anthropic", {"content": None}), ("groq", {"choices": []}),
                               ("groq", {"choices": [{"message": {"content": None}}]})):
            self.assertEqual(brains._said(provider, data), "", data)


if __name__ == "__main__":
    unittest.main()
