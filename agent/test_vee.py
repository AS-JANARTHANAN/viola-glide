"""Vee, the small mascot: every mood draws a full figure inside its square, and the moods look different."""
import unittest

import testkit
import vee

MOODS = ("working", "thinking", "waiting", "done", "idle")


class Mascot(unittest.TestCase):
    def test_every_cell_stays_in_the_square(self):
        for mood in MOODS:
            for i in range(120):
                for x, y, color in vee.vee_cells(mood, i / 15):
                    self.assertTrue(-0.1 <= x <= 13 and -3.3 <= y <= 13, (mood, i, x, y))
                    self.assertRegex(color, r"^#[0-9A-F]{6}$")

    def test_moods_do_not_look_the_same(self):
        self.assertEqual(len({tuple(vee.vee_cells(m, 1.0)) for m in MOODS}), len(MOODS))

    def test_it_blinks(self):
        white = vee.COLORS["w"]
        self.assertFalse([c for c in vee.vee_cells("idle", 0.05) if c[2] == white])
        self.assertTrue([c for c in vee.vee_cells("idle", 1.0) if c[2] == white])

    def test_only_waiting_shows_amber_and_only_done_a_check(self):
        def shows(mood, color):
            return any(c[2] == vee.COLORS[color] for i in range(30) for c in vee.vee_cells(mood, i / 10))
        self.assertEqual([m for m in MOODS if shows(m, "amber")], ["waiting"])
        self.assertEqual([m for m in MOODS if shows(m, "check")], ["done"])

    def test_the_hop_leaves_the_ground_and_lands(self):
        def top(t):
            return min(y for x, y, c in vee.vee_cells("done", t) if c == vee.COLORS["b"])
        self.assertLess(top(0.6), top(0) - 3)
        self.assertAlmostEqual(top(1.3), top(0), places=5)


if __name__ == "__main__":
    unittest.main()
