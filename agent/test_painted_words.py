"""Words read off a picture become labels: cut where the gap is wide, without arrows and stray letters."""
import unittest

import testkit
import drawn_text as dt


def word(line, x, text, w=40, h=16):
    return (line, x, 100, w, h, text)


class Pieces(unittest.TestCase):
    def test_one_label(self):
        self.assertEqual(dt.pieces([word(1, 0, "Color"), word(1, 46, "Boost")]), [("Color Boost", (0, 100, 86, 116))])

    def test_a_wide_gap_starts_another(self):
        self.assertEqual([t for t, _ in dt.pieces([word(1, 0, "File"), word(1, 90, "Edit")])], ["File", "Edit"])

    def test_the_arrow_of_a_tree_and_scraps(self):
        self.assertEqual([t for t, _ in dt.pieces([word(1, 0, ">", 8), word(1, 12, "Lights")])], ["Lights"])
        self.assertEqual(dt.pieces([word(1, 0, "x"), word(2, 0, "12")]), [])
        self.assertEqual([t for t, _ in dt.pieces([word(1, 0, "1080")])], ["1080"])

    def test_two_readings_together(self):
        a, b, c = ("Text", (0, 0, 40, 16)), ("Text+", (0, 0, 46, 16)), ("Titles", (100, 0, 150, 16))
        self.assertEqual(dt.merge([a], [b, c]), [b, c])
        self.assertEqual(dt.merge([b], [a]), [b])


if __name__ == "__main__":
    unittest.main()
