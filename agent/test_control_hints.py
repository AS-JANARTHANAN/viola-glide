"""A control without a name gets one from its tooltip or from what its maker called it, if that says anything."""
import unittest

import testkit
import screen_eye as eye


class Hints(unittest.TestCase):
    def test_hints(self):
        for tip, maker, want in (("Safe  area", "x", "Safe area"), ("", "main.bar.btnSafeArea", "~Safe Area"), ("", "play_pause", "~play pause"),
                                 ("", "m_lblTitle", "~Title"), ("", "radix-12", ""), ("", "a1b2c3d4e5f6", ""), ("", "Frame12345", ""), ("", "ok", ""), ("", "", "")):
            self.assertEqual(eye.hint_of(tip, maker), want, (tip, maker))

    def test_the_page_is_the_biggest_document(self):
        doc = lambda box, name="": eye.Node(None, eye.DOC, name, rect=box)  # noqa: E731
        big = doc((0, 0, 900, 700), "Page")
        self.assertIs(eye.page_of([doc((0, 0, 10, 10)), doc((0, 0, 200, 200)), big, eye.Node(None, 50000, "x", rect=(0, 0, 2000, 2000))]), big)
        self.assertIsNone(eye.page_of([]))


if __name__ == "__main__":
    unittest.main()
