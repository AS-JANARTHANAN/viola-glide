"""The name of a number box: the words beside it, else what its maker called it."""
import unittest

import testkit
import number_box as nb


class Names(unittest.TestCase):
    def test_names(self):
        for beside, maker, want in (("Color Boost:", "main.x", "Color Boost"), ("", "main.gammaYLabelSlider", "Gamma Y"), ("", "a.m_softnessSpinBox2", "Softness"),
                                    ("12", "main.midDetailEdit", "Mid Detail"), ("", "", "")):
            self.assertEqual(nb.name_of(beside, maker), want, (beside, maker))

    def test_the_panel_of_a_box(self):
        self.assertEqual(nb.panel_of("resolve.exe", "gain y"), "~Color Wheels")
        self.assertEqual(nb.panel_of("resolve.exe", "size"), "~Window")
        self.assertEqual(nb.panel_of("resolve.exe", "volume"), "")
        self.assertEqual(nb.panel_of("other.exe", "gain y"), "")


if __name__ == "__main__":
    unittest.main()
