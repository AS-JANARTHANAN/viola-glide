"""How bright a face and a picture are, measured without the black bars."""
import unittest

import testkit
from PIL import Image, ImageDraw

import number_box as nb


class Light(unittest.TestCase):
    def test_the_bars_of_a_viewer_are_not_the_picture(self):
        img = Image.new("RGB", (400, 200), (20, 20, 20))
        ImageDraw.Draw(img).rectangle((100, 0, 299, 199), fill=(200, 100, 50))
        left, top, right, bottom = nb.video_part(img, (1000, 500, 1400, 700))
        self.assertAlmostEqual(left, 1100, delta=4)
        self.assertAlmostEqual(right, 1300, delta=4)
        self.assertEqual((top, bottom), (500, 700))

    def test_each_side_of_a_face(self):
        img = Image.new("L", (200, 200), 0)
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, 99, 199), fill=51)
        draw.rectangle((100, 0, 199, 199), fill=204)
        got = nb.skin(img, (0, 0, 200, 200))
        self.assertAlmostEqual(got["left"], 20, delta=1)
        self.assertAlmostEqual(got["right"], 80, delta=1)

    def test_flat_footage_has_no_real_black(self):
        flat, full = Image.new("L", (100, 100), 100), Image.linear_gradient("L").resize((100, 100))
        self.assertGreater(nb.tones(flat)[0], nb.FLAT)
        self.assertLess(nb.tones(full)[0], nb.tones(full)[1])


if __name__ == "__main__":
    unittest.main()
