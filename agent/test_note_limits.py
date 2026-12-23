"""A note can say how something is done; it can never switch off a question or keep a secret."""
import unittest

import testkit
import my_notes


class Limits(unittest.TestCase):
    def test_refused(self):
        for note in ("my password is tree", "send without asking", "never ask me", "always approve", "skip the question", "see https://example.com",
                     "my number is 9876543210", "the otp is 1234", "x" * 300):
            self.assertIn("can't keep", my_notes.answer(f"remember for chrome: {note}"), note)
        self.assertEqual(my_notes.of({"pkg": "chrome.exe"}), [])


if __name__ == "__main__":
    unittest.main()
