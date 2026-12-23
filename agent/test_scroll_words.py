""""Scroll down a little", "keela po", "page up": done at once, without a model."""
import unittest

import testkit
import screen_plan as sp


class Scroll(unittest.TestCase):
    def test_all_ways(self):
        for said, way, amount in (("scroll down", "down", "normal"), ("scroll up a little", "up", "little"), ("keela po", "down", "normal"), ("konjam mela scroll pannu", "up", "little"),
                                  ("scroll down a page", "down", "page"), ("scroll", "down", "normal"), ("please scroll down", "down", "normal"), ("கீழே போ", "down", "normal")):
            self.assertEqual(sp.instant(said), [{"action": "scroll", "dir": way, "amount": amount}], said)

    def test_keys_of_a_page(self):
        for said, keys in (("page down", "pagedown"), ("refresh", "f5"), ("reload the page", "f5"), ("new tab", "ctrl+t"), ("next tab", "ctrl+tab"), ("press enter", "enter"), ("hit the escape key", "escape")):
            self.assertEqual(sp.instant(said), [{"action": "key", "keys": keys}], said)

    def test_more_than_that_is_thought_about(self):
        for said in ("scroll down and click the second link", "down", "up", "press the red button", "scroll to the price list", ""):
            self.assertIsNone(sp.instant(said), said)


if __name__ == "__main__":
    unittest.main()
