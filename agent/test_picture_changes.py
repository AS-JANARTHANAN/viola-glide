"""Did the screen change? A blinking cursor doesn't count, and neither does the pressed button itself."""
import unittest

import testkit
from PIL import Image, ImageDraw

import screen_eye as eye


def screen(*boxes):
    img = Image.new("RGB", (1024, 640), (30, 30, 30))
    for box in boxes:
        ImageDraw.Draw(img).rectangle(box, fill=(220, 220, 220))
    return eye.grid(img)


class Changes(unittest.TestCase):
    def test_the_same(self):
        self.assertIsNone(eye.changed(screen(), screen()))
        self.assertEqual(eye.share(screen(), screen()), 0)

    def test_where_it_changed(self):
        left, top, right, bottom = eye.changed(screen(), screen((512, 320, 767, 479)))
        for got, want in ((left, 0.5), (top, 0.5), (right, 0.75), (bottom, 0.75)):
            self.assertAlmostEqual(got, want, delta=0.02)

    def test_a_blinking_cursor(self):
        self.assertGreater(eye.share(screen(), screen((100, 100, 103, 106))), 0)
        self.assertIsNone(eye.changed(screen(), screen((100, 100, 103, 106))))

    def test_the_pressed_button_does_not_count(self):
        a, b = screen(), screen((512, 320, 767, 479))
        self.assertIsNone(eye.changed(a, b, skip=(0.5, 0.5, 0.75, 0.75)))
        self.assertIsNotNone(eye.changed(a, b, skip=(0, 0, 0.1, 0.1)))

    def test_without_an_earlier_picture_everything_is_new(self):
        self.assertEqual(eye.changed(None, screen()), (0.0, 0.0, 1.0, 1.0))
        self.assertEqual(eye.share(None, screen()), 1.0)

    def test_focus_alone_is_no_result(self):
        a = "Window: x\n1 [button, focused] Play\n2 [field] Name"
        self.assertEqual(eye.content(a), eye.content(a.replace(", focused", "")))
        self.assertNotEqual(eye.content(a), eye.content(a.replace("Play", "Pause")))


if __name__ == "__main__":
    unittest.main()
