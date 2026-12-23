"""A step counts as done only when the screen shows it; otherwise the answer says what is wrong."""
import unittest

import testkit
import screen_agent as sa


class Done(unittest.TestCase):
    def outcome(self, act, **state):
        return sa._outcome(act, state)

    def test_an_app_in_front(self):
        self.assertTrue(self.outcome({"action": "open_app", "app": "Chrome"}, pkg="chrome.exe", screen="Window: x")[0])
        ok, why = self.outcome({"action": "open_app", "app": "Chrome"}, pkg="notepad.exe", screen="Window: list")
        self.assertFalse(ok)
        self.assertIn("isn't in front", why)

    def test_a_web_page(self):
        act = {"action": "open_url", "url": "https://www.example.com/a"}
        self.assertTrue(self.outcome(act, screen="Page: example.com/a")[0])
        self.assertFalse(self.outcome(act, screen="Page: other.test/a")[0])
        self.assertTrue(self.outcome(act, screen="")[0], "a page that is still loading is no failure")

    def test_a_press_that_did_nothing(self):
        self.assertEqual(self.outcome({"action": "tap"}, moved=False), (False, "CHANGED NOTHING on the screen"))
        self.assertTrue(self.outcome({"action": "tap"}, moved=True)[0])
        self.assertTrue(self.outcome({"action": "tap"}, moved=False, mode="guide")[0], "it only pointed")
        self.assertFalse(self.outcome({"action": "tap"}, error="gone")[0])


if __name__ == "__main__":
    unittest.main()
