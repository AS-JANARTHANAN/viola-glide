""""Type hello" goes in at once; a sentence that says where, or what about, is thought about."""
import unittest

import testkit
import screen_plan as sp


class Type(unittest.TestCase):
    def test_plain_words(self):
        self.assertEqual(sp.instant("type Hello World"), [{"action": "type", "text": "Hello World"}])
        self.assertEqual(sp.instant('Type "good morning"'), [{"action": "type", "text": "good morning"}])

    def test_thought_about(self):
        for said in ("type hello in the search box", "type a mail to Asha", "type my name", "type it again", "type"):
            self.assertIsNone(sp.instant(said), said)

    def test_undo_and_back(self):
        for said, action in (("undo", "undo"), ("undo that", "undo"), ("redo it", "redo"), ("go back", "back"), ("pinnadi po", "back"), ("அன்டூ பண்ணு", "undo")):
            self.assertEqual(sp.instant(said), [{"action": action}], said)


if __name__ == "__main__":
    unittest.main()
