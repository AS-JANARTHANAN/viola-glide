"""The node with the red outline, found in a picture of the node graph."""
import unittest

import testkit
from PIL import Image, ImageDraw

import number_box as nb


class Node(unittest.TestCase):
    def test_found(self):
        img = Image.new("RGB", (400, 300), (30, 30, 30))
        ImageDraw.Draw(img).rectangle((100, 80, 200, 160), outline=(230, 60, 50), width=2)
        x, y = nb.outlined(img)
        self.assertAlmostEqual(x, 150, delta=2)
        self.assertAlmostEqual(y, 120, delta=2)

    def test_none_without_an_outline(self):
        img = Image.new("RGB", (400, 300), (30, 30, 30))
        self.assertIsNone(nb.outlined(img))
        ImageDraw.Draw(img).rectangle((10, 10, 30, 30), fill=(230, 60, 50))
        self.assertIsNone(nb.outlined(img), "a small red thing is not the outline")

    def test_colour_or_grey(self):
        self.assertFalse(nb.colourful(Image.new("RGB", (5, 5), (90, 90, 90))))
        self.assertTrue(nb.colourful(Image.new("RGB", (5, 5), (200, 60, 60))))


if __name__ == "__main__":
    unittest.main()
