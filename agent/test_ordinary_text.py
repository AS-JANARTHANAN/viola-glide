"""Hiding secrets leaves ordinary text alone, and is quick enough for every name on a screen."""
import unittest

import testkit
import time

import redact


class Ordinary(unittest.TestCase):
    def test_left_alone(self):
        for text in ("step 3: tap | model 0.83s | 512 tokens used", "basic colours, bearer of news", "organisation chart", "org_chart_final_version", "https://example.com/a?page=2", "http://localhost:5173/@vite/client", "https://example.com:8080/@someone",
                     "Forgot password?", "The secret of good light", "mail me: someone@example.com", "", "விளக்கை அதிகப்படுத்து"):
            self.assertEqual(redact.clean(text), text)
        self.assertEqual(redact.clean(None), "")

    def test_quick(self):
        began = time.perf_counter()
        for _ in range(150):
            redact.clean("Export selected clips")
        self.assertLess(time.perf_counter() - began, 0.1, "one screen has about 150 names")
        began = time.perf_counter()
        for piece in ("a:", "://", "key=", "Authorization ", "sk-", "eyJ.", "org_"):
            redact.clean(piece * 20_000)
        self.assertLess(time.perf_counter() - began, 5)


if __name__ == "__main__":
    unittest.main()
