"""Which version is newer: numbers by value, a finished one after its betas, drafts and nonsense left out."""
import unittest
from unittest import mock

import testkit
import updates


class Versions(unittest.TestCase):
    def test_order(self):
        rising = ["0.9.9", "0.10.0-beta.2", "0.10.0-beta.10", "0.10.0-rc.1", "0.10.0", "v1.0.0"]
        self.assertEqual(sorted(reversed(rising), key=updates.order), rising)

    def test_no_versions(self):
        for bad in ("", None, "1.0", "latest", "1.0.0; rm", "1.0.0-" + "x" * 50):
            self.assertIsNone(updates.order(bad), bad)

    def test_newest(self):
        self.assertEqual(updates.newest([{"tag_name": "v0.2.0"}, {"tag_name": "v9.0.0", "draft": True}, {"tag_name": "nightly"}, "x", {}]), "v0.2.0")
        for nothing in ([], None, {"message": "Not Found"}):
            self.assertEqual(updates.newest(nothing), "")

    def test_what_is_said(self):
        self.assertIn("newest one", updates.answer(lambda: [{"tag_name": "v0.0.1"}]))
        self.assertIn("Viola 99.0.0 is there", updates.answer(lambda: [{"tag_name": "v99.0.0"}]))
        with mock.patch("builtins.print"):
            self.assertIn("couldn't reach", updates.answer(lambda: 1 / 0))

    def test_only_a_question_about_viola_asks_github(self):
        for yes in ("check for Viola updates", "Which version are you?", "update glide"):
            self.assertTrue(updates.asked(yes), yes)
        for no in ("check for updates in Chrome", "update the title", "is there a new version of Blender"):
            self.assertFalse(updates.asked(no), no)


if __name__ == "__main__":
    unittest.main()
