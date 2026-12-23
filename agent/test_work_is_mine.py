"""A model that asks the user to click gets the work back; what only the user can do is really asked."""
import unittest

import testkit
import screen_plan as sp

SCREEN = "1 [button] Next"


class Mine(unittest.TestCase):
    def flow(self, question):
        f = sp.Flow(SCREEN)
        f._take([{"action": "ask", "question": question}])
        return f

    def test_handed_back(self):
        for q in ("Please click on the clip, then tell me.", "Could you scroll down to the footer?", "You need to select the layer first."):
            f = self.flow(q)
            self.assertEqual(list(f), [], q)
            self.assertIn("your job", f.wrong)

    def test_really_theirs(self):
        for q in ("Please sign in and tell me when you are done.", "Can you type the code from the captcha?", "Which of the two files do you mean?"):
            f = self.flow(q)
            self.assertEqual([a["action"] for a in f], ["ask"], q)
            self.assertEqual(f.wrong, "")

    def test_nothing_after_it_was_stopped(self):
        f = sp.Flow(SCREEN)
        f.close()
        f._take([{"action": "tap", "n": 1, "name": "Next"}])
        self.assertEqual(list(f), [])

    def test_never_more_than_sixteen(self):
        f = sp.Flow(SCREEN)
        for _ in range(3):
            f._take([{"action": "tap", "n": 1, "name": "Next"}] * 10)
        self.assertEqual(len(f), 16)


if __name__ == "__main__":
    unittest.main()
