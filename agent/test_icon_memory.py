"""A nameless icon that was found once is pressed at once the next time, but only on the same page of the same app."""
import unittest

import testkit
import icons
import paths

PAGE = "1 [button] Undo\n2 [button] Export\n3 [button] (icon at 500 800)\n4 [button] (icon at 700 800)"


class Icons(unittest.TestCase):
    def setUp(self):
        paths.data(icons.FILE).unlink(missing_ok=True)

    def test_which_icon_a_tap_means(self):
        self.assertEqual(icons.at(PAGE, {"n": 3}), (500, 800))
        self.assertEqual(icons.at(PAGE, {"x": 510, "y": 790}), (500, 800))
        self.assertIsNone(icons.at(PAGE, {"x": 600, "y": 800}))
        self.assertIsNone(icons.at(PAGE, {"n": 1}))
        self.assertIsNone(icons.at(PAGE, {"x": "left", "y": 5}))

    def test_learned_and_found_again(self):
        icons.learn("edits", "play", (500, 800), PAGE)
        self.assertEqual(icons.find("edits", "play", PAGE), {"action": "tap", "n": 3, "label": "play"})
        moved = PAGE.replace("3 [button] (icon at 500 800)", "9 [button] (icon at 510 805)")
        self.assertEqual(icons.find("edits", "play", moved)["n"], 9)

    def test_not_elsewhere(self):
        icons.learn("edits", "play", (500, 800), PAGE)
        self.assertIsNone(icons.find("capcut", "play", PAGE))
        self.assertIsNone(icons.find("edits", "pause", PAGE))
        self.assertIsNone(icons.find("edits", "play", PAGE.replace("Undo", "Home").replace("Export", "Profile")))
        self.assertIsNone(icons.find("edits", "play", PAGE.replace("500 800", "100 100")))

    def test_two_icons_that_close_are_not_guessed(self):
        icons.learn("edits", "play", (500, 800), PAGE)
        self.assertIsNone(icons.find("edits", "play", PAGE + "\n5 [button] (icon at 515 800)"))

    def test_a_wrong_one_is_forgotten(self):
        icons.learn("edits", "play", (500, 800), PAGE)
        icons.forget("edits", "play")
        self.assertIsNone(icons.find("edits", "play", PAGE))

    def test_a_broken_file_is_an_empty_one(self):
        paths.data(icons.FILE).write_text("[1", encoding="utf-8")
        self.assertIsNone(icons.find("edits", "play", PAGE))


if __name__ == "__main__":
    unittest.main()
