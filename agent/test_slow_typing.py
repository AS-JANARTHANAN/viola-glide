"""How long a slow step may take: typing at a chosen speed, or a long script."""
import unittest

import testkit
import screen_agent as sa


class Slow(unittest.TestCase):
    def test_times(self):
        self.assertEqual(sa.typing_time({"action": "type", "text": "x" * 100, "wpm": 60}), 50 + 100 * 12 / 60)
        self.assertGreater(sa.typing_time({"action": "type", "text": "x" * 100, "wpm": 10}), sa.typing_time({"action": "type", "text": "x" * 100, "wpm": 60}))
        self.assertGreater(sa.typing_time({"action": "script"}), 600)

    def test_no_speed_no_extra_time(self):
        for wpm in (None, 0, "", "fast"):
            self.assertEqual(sa.typing_time({"action": "type", "text": "hello", "wpm": wpm}), 0.0, wpm)

    def test_a_silly_speed_has_limits(self):
        self.assertEqual(sa.typing_time({"text": "x" * 100, "wpm": 0.001}), sa.typing_time({"text": "x" * 100, "wpm": 5}))


if __name__ == "__main__":
    unittest.main()
