"""The model that answers soonest just now is asked first; one slow answer doesn't count forever."""
import unittest
from unittest import mock

import testkit
import brains


@mock.patch.object(brains, "_mine", lambda env: ["groq:chosen"])
class Pace(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(brains._took, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_usual_order(self):
        self.assertEqual(brains.pace("groq:chosen"), 0)
        self.assertLess(brains.pace("groq:a"), brains.pace("gemini:a"))
        self.assertLess(brains.pace("gemini:a"), brains.pace("ollama:a"))
        self.assertGreater(brains.pace("groq:openai/gpt-oss-20b"), brains.pace("groq:openai/gpt-oss-120b"))

    def test_measured(self):
        brains._note_pace("gemini:a", 10)
        self.assertEqual(brains.pace("gemini:a"), 10)
        for _ in range(8):
            brains._note_pace("gemini:a", 1)
        self.assertLess(brains.pace("gemini:a"), 1.3)


if __name__ == "__main__":
    unittest.main()
