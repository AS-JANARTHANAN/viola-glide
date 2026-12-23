""""Close everything except Chrome and Claude", in English, Tamil and a mix."""
import unittest

import testkit
import screen_plan as sp


class CloseOthers(unittest.TestCase):
    def test_who_stays(self):
        for said, stay in (("close everything except chrome and claude", "chrome and claude"), ("close all other apps except Edits", "Edits"), ("quit all the apps but not chrome", "chrome"),
                           ("chrome claude thavira ellathaium close pannu", "chrome claude"), ("close all apps except chrome so the laptop is faster", "chrome")):
            self.assertEqual(sp.keep_open(said).lower(), stay.lower(), said)

    def test_names_in_tamil_letters(self):
        self.assertIn("chrome", sp.keep_open("குரோம் தவிர எல்லா ஆப்பும் க்ளோஸ் பண்ணு"))

    def test_other_wishes(self):
        for said in ("close chrome", "close everything", "open all apps except chrome", "close the tab", ""):
            self.assertEqual(sp.keep_open(said), "", said)

    def test_it_is_one_step(self):
        self.assertEqual(sp.instant("close everything except chrome"), [{"action": "window", "do": "close_others", "keep": "chrome"}])


if __name__ == "__main__":
    unittest.main()
