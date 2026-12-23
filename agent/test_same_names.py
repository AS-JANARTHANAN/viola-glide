"""Two things with the same name are told apart by where they are."""
import unittest

import testkit
import laptop_screen as ls


class Names(unittest.TestCase):
    def test_two(self):
        self.assertEqual(ls.where_words([(0, 100, 10, 110), (0, 0, 10, 10)]), ["The bottom one", "The top one"])
        self.assertEqual(ls.where_words([(0, 0, 10, 10), (300, 0, 310, 10)]), ["The left one", "The right one"])
        self.assertEqual(ls.where_words([(0, 0, 10, 10), (300, 0, 310, 10)], tamil=True), ["இடது பக்கம்", "வலது பக்கம்"])

    def test_more_in_reading_order(self):
        self.assertEqual(ls.where_words([(300, 0, 310, 10), (0, 100, 10, 110), (0, 2, 10, 12)]), ["The second one", "The third one", "The first one"])

    def test_how_well_a_name_fits(self):
        scores = [ls.name_score("export", x) for x in ("Export (Ctrl+E)", "Export video", "Quick export", "Import")]
        self.assertEqual(scores, [4.0, 3.0, 2.0, 0.0])
        self.assertEqual(ls.name_score("video export", "Export this video"), 1.5)
        self.assertEqual(ls.plain_name("Design Tab"), "design")
        self.assertEqual(ls.plain_name("Tab"), "tab", "a kind alone is still a name")

    def test_the_name_out_of_a_description(self):
        for said, want in (("the Export button, top right of the toolbar", "Export"), ("Play icon", "Play"), ('"Save" at the top', "Save"), ("", "")):
            self.assertEqual(ls.short_name(said), want, said)

    def test_beside_the_box(self):
        self.assertEqual(ls.fits("~Safe Area"), "Safe Area")
        self.assertEqual(ls.fits("(icon at 5 6)"), "")
        self.assertLessEqual(len(ls.fits("a very long name of a button that never ends")), 33)


if __name__ == "__main__":
    unittest.main()
