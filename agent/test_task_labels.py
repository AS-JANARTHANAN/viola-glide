"""A task and each of its steps in two or three words, for the bar and the list."""
import unittest

import testkit
import screen_agent as sa


class Labels(unittest.TestCase):
    def test_tasks(self):
        for goal, want in (("please search Flipkart for shoes under 2000", "Searching Flipkart"), ("open the calculator", "Opening Calculator"), ("UNDO that", "Undoing"),
                           ("reply to mum on WhatsApp", "Replying on WhatsApp"), ("scroll a little", "Scrolling"), ("", "Working")):
            self.assertEqual(sa.short_label(goal), want, goal)
        self.assertLessEqual(len(sa.short_label("open " + "x" * 80)), 28)

    def test_steps(self):
        screen = {"screen": "7 [button] Add to cart now please"}
        for act, want in (({"action": "tap", "n": 7}, "Tapping Add to cart"), ({"action": "tap", "n": 9}, "Tapping"), ({"action": "open_url", "url": "https://www.example.com/a"}, "Opening example.com"),
                          ({"action": "key", "keys": "ctrl+s"}, "Pressing ctrl+s"), ({"action": "clip", "to": 3}, "Opening clip 3"), ({"action": "window", "do": "minimize", "app": "chrome"}, "Minimizing Chrome"),
                          ({"action": "set", "values": {"Gamma": 1}}, "Setting Gamma"), ({"action": "scroll"}, "Scrolling")):
            self.assertEqual(sa._step_label(act, screen), want, act)


if __name__ == "__main__":
    unittest.main()
