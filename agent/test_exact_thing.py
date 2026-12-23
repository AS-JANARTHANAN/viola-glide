""""Text+" is not "Text": the thing the goal names is taken when the chosen one is only similar."""
import unittest

import testkit
import screen_plan as sp

NAMES = {1: "Text", 2: "Text+", 3: "Layer 1", 4: "Layer 12", 5: "Texture"}


class Exact(unittest.TestCase):
    def test_put_right(self):
        self.assertEqual(sp._exact("Text", "add Text+ to the title", NAMES), 2)
        self.assertEqual(sp._exact("Layer 1", "hide layer 12", NAMES), 4)

    def test_left_alone(self):
        for label, goal in (("Text", "add text"), ("Text", "add a texture"), ("Text", "add a title"), ("Layer 1", "hide layer 1 and layer 12")):
            self.assertIsNone(sp._exact(label, goal, NAMES), (label, goal))

    def test_several_of_that_name(self):
        self.assertIsNone(sp._exact("Text", "add text+", {**NAMES, 9: "Text+"}))

    def test_signs_by_their_names(self):
        for name, sign in (("Plus", "+"), ("multiply by", "*"), ("five", "5"), ("×", "*"), ("Save…", "save"), ("Mr. Fox", "mr fox")):
            self.assertEqual(sp._plain(name), sign, name)


if __name__ == "__main__":
    unittest.main()
