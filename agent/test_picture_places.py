"""A place on the 0-1000 grid becomes a place in the picture, for every kind of action."""
import unittest

import testkit
import screen_plan as sp


class Places(unittest.TestCase):
    def test_points(self):
        self.assertEqual(sp.to_pixels({"action": "click_at", "x": 500, "y": 250, "what": "b"}, 1280, 720), {"action": "click_at", "x": 640.0, "y": 180.0, "what": "b"})
        got = sp.to_pixels({"x": 0, "y": 0, "x2": 1000, "y2": 1000, "w": 100, "h": 100}, 1280, 720)
        self.assertEqual((got["x2"], got["y2"], got["w"], got["h"]), (1280, 720, 128, 72))

    def test_paths(self):
        got = sp.to_pixels({"path": [[0, 0], [1000, 500], ["x", 1], [5]], "at": [500, 500]}, 200, 100)
        self.assertEqual((got["path"], got["at"]), ([[0, 0], [200, 50]], [100, 50]))

    def test_the_original_is_not_changed_and_other_numbers_stay(self):
        act = {"action": "tap", "n": 7, "x": None}
        self.assertEqual(sp.to_pixels(act, 1280, 720), act)


if __name__ == "__main__":
    unittest.main()
