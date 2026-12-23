""""Undo that": what was done, newest first, and never something that can't be taken back."""
import unittest

import testkit
import screen_agent as sa


class UndoTask(unittest.TestCase):
    def setUp(self):
        sa._history["phone"] = []

    def test_newest_first(self):
        sa._did("phone", {"action": "tap"}, "Tapped Like")
        sa._did("phone", {"action": "scroll"}, "Scrolled")
        sa._did("phone", {"action": "type", "text": "hello"}, "Typed")
        goal = sa.undo_goal("phone", "the text")
        self.assertIn("1) Typed 'hello'; 2) Tapped Like", goal)
        self.assertNotIn("Scrolled", goal)
        self.assertIn("user request: the text", goal)
        self.assertIn("Never send, delete, buy", goal)

    def test_nothing_was_done(self):
        self.assertIn("nothing recorded", sa.undo_goal("phone"))

    def test_only_the_last_ones(self):
        for i in range(20):
            sa._did("phone", {"action": "tap"}, f"Tap {i}.")
        self.assertEqual((len(sa._history["phone"]), sa._history["phone"][-1]), (12, "Tap 19."))


if __name__ == "__main__":
    unittest.main()
