""""Where do I click?" points, "just watch" only looks, "in the background" stays out of the way."""
import unittest

import testkit
import screen_plan as sp


class Modes(unittest.TestCase):
    def test_modes(self):
        for said, mode in (("where do I click to save", "guide"), ("show me where the crop tool is", "guide"), ("where is the export button", "guide"), ("save button enga iruku", "guide"),
                           ("எங்க கிளிக் பண்ணனும்", "guide"), ("just watch my screen", "observe"), ("don't touch anything", "observe"), ("paathuttu mattum iru", "observe"),
                           ("do it in the background", "background"), ("take control", "drive"), ("open chrome", ""), ("where is my order", ""), ("", ""), (None, "")):
            self.assertEqual(sp.mode_of(said), mode, said)

    def test_numbers_are_not_for_the_user(self):
        self.assertEqual(sp.told("Click the T icon (number 5) to add text."), "Click the T icon to add text.")
        self.assertEqual(sp.told("MODE guide is on. Press Save."), "Press Save.")
        self.assertEqual(sp.told("(number 5)"), "(number 5)")
        self.assertEqual(sp.told(None), "")

    def test_the_number_in_an_answer(self):
        screen = "5 [button] Save\n6 [text] Price"
        self.assertEqual(sp.said_number("Press Save (number 5).", screen), 5)
        for text in ("Press element 6", "Press element 9", "number 5 or number 6", "Press 5", ""):
            self.assertEqual(sp.said_number(text, screen), 0, text)

    def test_the_name_counts_more_than_a_wrong_number(self):
        screen = "3 [text, in open menu] Restore pages?\n4 [button, in open menu] Restore\n5 [field] Address bar = C:/x\n6 [button] Crop\n7 [button] (icon at 40 90)\n8 [button] Share\n9 [button] Share"
        self.assertEqual(sp.said_number("Tap the Crop button (element 4) to crop.", screen), 6)
        self.assertEqual(sp.said_number("Tap the crop button (element 6).", screen), 6)
        self.assertEqual(sp.said_number("Click the T icon (number 5).", screen), 0, "it is asked once more")
        self.assertEqual(sp.said_number("Click the T icon (number 7).", screen), 7, "an icon without a name goes by its number")
        self.assertEqual(sp.said_number("Click Share (number 4).", screen), 0, "it could be either")
        self.assertEqual(sp.said_number("Click Share (number 9).", screen), 9)
        self.assertEqual(sp.said_number("க்ராப் பட்டனை அழுத்துங்க (number 6).", screen), 6)
        self.assertEqual(sp.said_number("Crop பட்டனை அழுத்துங்க (number 4).", screen), 6)


if __name__ == "__main__":
    unittest.main()
