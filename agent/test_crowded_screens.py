"""A crowded program window: plain labels are dropped first, tools and open menus never."""
import unittest

import testkit
import screen_plan as sp


class Crowded(unittest.TestCase):
    def test_what_goes_first(self):
        lines = ["1 [button] Render", "2 [drawn] Timeline", "3 [item, in open menu] Paste"] + [f"{i} [text] label {i}" for i in range(10, 60)]
        got = sp.compact("\n".join(lines), max_lines=20)
        for part in ("Render", "Timeline", "Paste", "small labels left out"):
            self.assertIn(part, got)
        self.assertLessEqual(len(got.splitlines()), 21)

    def test_worth(self):
        for line, worth in (("Window: x", 0), ("1 [field, focused] a", 0), ("1 [button] Save", 1), ("1 [button] ~icon_save", 2), ("1 [item] a", 2), ("1 [text] a", 3), ("1 [button, disabled] a", 3)):
            self.assertEqual(sp._worth(line), worth, line)

    def test_long_labels_are_cut(self):
        self.assertLessEqual(len(sp.compact("1 [button] " + "word " * 100)), 95)
        self.assertEqual(sp.compact("\n\n"), "")


if __name__ == "__main__":
    unittest.main()
