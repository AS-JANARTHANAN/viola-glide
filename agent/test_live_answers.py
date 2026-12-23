"""An answer read while it is being written: words arrive one by one, and the rest is dropped when enough is there."""
import unittest
from unittest import mock

import testkit
import json
from contextlib import contextmanager

import brains


class Stream:
    def __init__(self, *rows, status=200, text=""):
        self.status_code, self.text, self.rows = status, text, rows

    def read(self):
        pass

    def iter_lines(self):
        for r in self.rows:
            yield r if isinstance(r, str) else "data: " + json.dumps(r)


def openai(word):
    return {"choices": [{"delta": {"content": word}}]}


class Live(unittest.TestCase):
    def read(self, provider, *rows, feed=None, **kw):
        self.seen = []

        @contextmanager
        def stream(method, url, headers, json, timeout):
            self.url, self.body = url, json
            yield Stream(*rows, **kw)
        with mock.patch.object(brains, "client", lambda: mock.Mock(stream=stream)):
            return brains._streamed(provider, "https://x/m:generateContent", {}, {}, 5, feed or (lambda t: self.seen.append(t)))[1]

    def test_word_by_word(self):
        self.assertEqual(self.read("groq", ": ping", "", openai("Hel"), openai(None), openai("lo"), "data: [DONE]"), "Hello")
        self.assertEqual(self.seen, ["Hel", "Hello"])
        self.assertTrue(self.body["stream"])

    def test_gemini_and_anthropic(self):
        self.assertEqual(self.read("gemini", {"candidates": [{"content": {"parts": [{"text": "a"}]}}]}), "a")
        self.assertIn("streamGenerateContent?alt=sse", self.url)
        self.assertEqual(self.read("anthropic", {"type": "message_start"}, {"type": "content_block_delta", "delta": {"text": "b"}}), "b")

    def test_enough_is_enough(self):
        self.assertEqual(self.read("groq", openai("a"), openai("b"), feed=lambda t: True), "a")

    def test_errors(self):
        self.assertIsNone(self.read("groq", status=429, text="slow"))
        with self.assertRaises(brains.Refused):
            self.read("groq", {"error": {"message": "overloaded"}})
        self.assertEqual(self.read("groq", openai("half"), {"error": {"message": "cut"}}), "half")


if __name__ == "__main__":
    unittest.main()
