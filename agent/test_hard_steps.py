"""When the stronger model takes over: two failures lately, or nothing to go by but the picture."""
import unittest

import testkit
import screen_plan as sp

FULL = {"screen": "\n".join(f"{i} [button] b{i}" for i in range(10)), "shot": "PIC"}


class Hard(unittest.TestCase):
    def test_failures(self):
        self.assertFalse(sp.hard(FULL, ["tapped", "FAILED: x"], False))
        self.assertTrue(sp.hard(FULL, ["FAILED: x", "CHANGED NOTHING"], False))
        self.assertTrue(sp.hard(FULL, ["FAILED: x"], True))
        self.assertFalse(sp.hard(FULL, ["FAILED: a", "FAILED: b", "ok", "ok", "ok", "ok"], False))

    def test_only_a_picture(self):
        self.assertTrue(sp.hard({"screen": "1 [button] x", "shot": "PIC"}, [], False))
        self.assertFalse(sp.hard({"screen": "1 [button] x"}, [], False))

    def test_big_tasks(self):
        long = "open the report, then copy the first table and paste it in a new sheet, then make the header bold and after that save it in the folder"
        for goal, pkg, big in (("cut the clip in davinci resolve", "", True), ("search a resolve tutorial on youtube", "", False), ("next clip", "resolve.exe", False),
                               ("make the sky a little warmer please", "resolve.exe", True), (long, "excel.exe", True), ("open chrome", "", False)):
            self.assertEqual(sp.big(goal, {"pkg": pkg}), big, goal)

    def test_small_wishes(self):
        self.assertTrue(sp.small("hide the axes"))
        for goal in ("hide the axes and render", "delete every light", "one two three four five six seven eight nine", "red, then blue"):
            self.assertFalse(sp.small(goal), goal)


if __name__ == "__main__":
    unittest.main()
