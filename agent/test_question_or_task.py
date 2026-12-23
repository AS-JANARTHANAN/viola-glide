"""A question about the screen is only answered; a wish is carried out."""
import unittest

import testkit
import screen_plan as sp


class Question(unittest.TestCase):
    def test_questions(self):
        for said in ("what is on this screen", "which app is open", "is this page open", "can you see the error", "what did I ask before", "intha page enna irukku", "how many tabs are open here"):
            self.assertTrue(sp.is_question(said), said)

    def test_wishes(self):
        for said in ("open chrome", "can you open the file", "what is this, delete it", "do the export", "click the button that is red", "find out what this costs", "make this window bigger"):
            self.assertFalse(sp.is_question(said), said)

    def test_does_it_ask_for_an_action(self):
        self.assertTrue(sp.asks_to_do("please open it"))
        self.assertFalse(sp.asks_to_do("nice picture"))


if __name__ == "__main__":
    unittest.main()
