"""What was done without a model, said plainly, and a failure is never called a success."""
import unittest

import testkit
import screen_agent as sa


class Words(unittest.TestCase):
    def test_done(self):
        for act, want in (({"action": "open_app", "app": "paint"}, "Paint is open."), ({"action": "open_url", "url": "https://www.example.com/x"}, "Opened example.com."), ({"action": "undo"}, "Undone."),
                          ({"action": "window", "do": "show_desktop"}, "Showing the desktop."), ({"action": "clip", "to": 2}, "Clip 2 is open."), ({"action": "odd"}, "Label.")):
            self.assertEqual(sa._said(act, "Label", True, "ok"), want)

    def test_not_done(self):
        self.assertEqual(sa._said({"action": "scroll"}, "", False, "CHANGED NOTHING on the screen"), "It doesn't scroll any further that way.")
        self.assertEqual(sa._said({"action": "tap"}, "", False, "FAILED: it is gone"), "That didn't work: it is gone")

    def test_a_row_of_steps(self):
        self.assertEqual(sa._in_words([{"action": "open_app", "app": "Paint"}, {"action": "set", "on": "Size", "value": 5}]), "open app 'Paint', set 'Size' to 5")


if __name__ == "__main__":
    unittest.main()
