""""Did we talk about…?": answered only from what is saved, and honest when nothing is."""
import unittest
from unittest import mock

import testkit
from datetime import datetime, timedelta, timezone

import file_service
import memory


class Recall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        now = datetime.now(timezone.utc)
        memory.log_interaction("chat", "the Globex offer is due on Friday", at=now - timedelta(days=3))
        memory.log_interaction("chat", "Globex wants a smaller price", at=now)

    def setUp(self):
        patch = mock.patch.object(file_service, "recall_file", return_value="nothing")
        self.files = patch.start()
        self.addCleanup(patch.stop)

    def test_found_oldest_first(self):
        said = memory.recall_history("what about the offer?", "Globex")
        self.assertTrue(said.startswith("FOUND"))
        self.assertLess(said.index("due on Friday"), said.index("smaller price"))

    def test_not_found_says_so(self):
        self.assertTrue(memory.recall_history("did we discuss Initech?", "Initech").startswith("NOTHING FOUND"))

    def test_words_like_mail_alone_are_not_enough(self):
        self.assertIn("specific key words", memory.recall_history("any mail?", "mail"))

    def test_a_file_answers_when_no_talk_does(self):
        self.files.return_value = "File evidence: page 2 says 40"
        self.assertEqual(memory.recall_history("the Initech price", "Initech"), "File evidence: page 2 says 40")


if __name__ == "__main__":
    unittest.main()
