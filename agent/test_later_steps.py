"""The second step of one decision runs only while its button is still the one the model saw."""
import unittest

import testkit
import screen_agent as sa

SEEN = "1 [button] Search\n2 [slider] Warmth at 10"


class Later(unittest.TestCase):
    def ok(self, act, now=SEEN, pkg="app", **more):
        return sa._still_valid(act, SEEN, "app", {"screen": now, "pkg": pkg, **more})

    def test_still_there(self):
        self.assertTrue(self.ok({"action": "tap", "n": 1}))
        self.assertTrue(self.ok({"action": "scroll"}))
        self.assertTrue(self.ok({"action": "type", "n": 0, "text": "x"}))

    def test_a_slider_with_another_number(self):
        self.assertTrue(self.ok({"action": "set", "n": 2}, SEEN.replace("at 10", "at 40")))

    def test_something_else_now(self):
        self.assertFalse(self.ok({"action": "tap", "n": 1}, SEEN.replace("Search", "Buy")))
        self.assertFalse(self.ok({"action": "tap", "n": 7}))
        self.assertFalse(self.ok({"action": "tap", "n": 1}, pkg="other"))
        self.assertFalse(self.ok({"action": "tap", "n": 1}, error="no"))
        self.assertFalse(self.ok({"action": "tap", "n": 1}, state="ended"))
        self.assertFalse(self.ok({"action": "open_url", "url": "https://example.com"}))
        self.assertFalse(self.ok({"action": "type", "text": "x"}), "no field was named")

    def test_one_step_or_more(self):
        self.assertTrue(sa._was_all("please open the Clock app", {"action": "open_app", "app": "Clock"}))
        self.assertFalse(sa._was_all("open the clock timer", {"action": "open_app", "app": "Clock"}))


if __name__ == "__main__":
    unittest.main()
