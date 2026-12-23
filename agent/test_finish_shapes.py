"""A finish that a model wrote in its own way is still a finish; nonsense is an invalid step, never a crash."""
import unittest

import testkit
import screen_agent as sa


class Finish(unittest.TestCase):
    def test_a_finish(self):
        for said in ({"done": "Found it here"}, {"answer": "Found it here"}, {"result": "Found it here"}, {"summary": "Found it here"}):
            got = sa._normal(said)
            self.assertEqual((got["action"], got["summary"]), ("done", "Found it here"), said)

    def test_a_plain_yes_is_no_answer(self):
        self.assertNotIn("action", sa._normal({"done": "true"}))
        self.assertNotIn("action", sa._normal({"done": True}))

    def test_steps(self):
        self.assertEqual(sa._normal([{"action": "tap", "n": 1}]), {"actions": [{"action": "tap", "n": 1}]})
        self.assertEqual(sa._normal({"action": "tap", "n": 1}), {"action": "tap", "n": 1})
        for bad in ([], ["tap"], "tap", None, 5):
            self.assertEqual(sa._normal(bad), {}, bad)


if __name__ == "__main__":
    unittest.main()
