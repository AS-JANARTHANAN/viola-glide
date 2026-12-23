"""A painted word gets a number only when no real button has it already, and only inside the window."""
import unittest

import testkit
import drawn_text as dt

AREA = (0, 0, 300, 300)


class Places(unittest.TestCase):
    def test_where_it_is(self):
        self.assertEqual(dt.where((0, 0, 10, 10), AREA), "top left")
        self.assertEqual(dt.where((140, 140, 160, 160), AREA), "middle middle")
        self.assertEqual(dt.where((290, 290, 300, 300), AREA), "bottom right")

    def test_only_what_is_missing(self):
        found = [("Export", (10, 10, 60, 26)), ("Titles", (100, 100, 150, 116)), ("Outside", (400, 10, 450, 26))]
        self.assertEqual(dt.missing(found, {1: (0, 0, 80, 30)}, {1: "Export"}, AREA), [found[1]])

    def test_another_word_on_a_button_is_kept(self):
        found = [("Export", (10, 10, 60, 26))]
        self.assertEqual(dt.missing(found, {1: (0, 0, 80, 30)}, {1: "Panel"}, AREA), found)

    def test_no_more_than_the_model_can_use(self):
        found = [(f"Word {i}", (10, i, 20, i + 2)) for i in range(150)]
        self.assertEqual(len(dt.missing(found, {}, {}, AREA)), dt.MOST)


if __name__ == "__main__":
    unittest.main()
