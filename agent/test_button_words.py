"""A short command that is the name of one button is pressed at once, never when it sends, deletes or buys."""
import unittest

import testkit
import screen_plan as sp

SCREEN = "\n".join(("1 [button] Play", "2 [button] Split", "3 [button] Video Clip", "4 [button] Delete", "5 [button] Text", "6 [tab] Text", "7 [button] ~captions", "8 [field] Undo"))


class Buttons(unittest.TestCase):
    def press(self, said, **kw):
        got = sp.on_screen(said, SCREEN, **kw)
        return got and got["n"]

    def test_by_name(self):
        for said, n in (("play", 1), ("please play the video now", 1), ("resume", 1), ("split", 2), ("press split", 2), ("open captions", 7), ("select the clip", 3), ("clip select pannu", 3), ("ப்ளே பண்ணு", 1)):
            self.assertEqual(self.press(said), n, said)

    def test_not_pressed(self):
        for said in ("delete", "delete this clip", "text", "undo", "play the third song in the list", "share", "", "make it brighter"):
            self.assertIsNone(self.press(said), said)

    def test_only_the_exact_name(self):
        self.assertIsNone(self.press("select the clip", loose=False))
        self.assertEqual(self.press("split", loose=False), 2)

    def test_what_is_left_of_a_sentence(self):
        for said, short in (("could you press the play button please", "press the play"), ("send it", ""), ("one two three four five six seven", "")):
            self.assertEqual(sp.short_words(said), short, said)


if __name__ == "__main__":
    unittest.main()
