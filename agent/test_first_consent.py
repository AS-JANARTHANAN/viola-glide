"""Without a clear yes on the first start nothing is allowed: a missing or broken file means no."""
import unittest
from unittest import mock

import testkit
import json
import os

import laptop_screen as ls

NONE = {"screen": False, "control": False, "mic": False}


class Consent(unittest.TestCase):
    def setUp(self):
        self.file = testkit.DATA / "yes.json"
        self.env = mock.patch.dict(os.environ, VIOLA_CONSENT_FILE=str(self.file))
        self.env.start()
        self.addCleanup(self.env.stop)

    def said(self, text):
        self.file.write_text(text, encoding="utf-8")
        return ls.consent()

    def test_no_clear_yes(self):
        self.file.unlink(missing_ok=True)
        self.assertEqual(ls.consent(), NONE)
        for text in ("", "[]", "{", '{"screen": true}', '{"v": true, "screen": true}', '{"v": 2, "screen": true}'):
            self.assertEqual(self.said(text), NONE, text)

    def test_only_what_was_allowed(self):
        self.assertEqual(self.said(json.dumps({"v": 1, "screen": True, "control": "yes", "mic": 1})), {**NONE, "screen": True})
        self.assertEqual(self.said("\ufeff" + json.dumps({"v": 1, "screen": True, "control": True, "mic": True})), dict.fromkeys(NONE, True))


if __name__ == "__main__":
    unittest.main()
