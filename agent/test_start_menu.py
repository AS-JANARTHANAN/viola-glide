""""Open X" for any program in the Start menu: the right one, also by a short or a joined name."""
import unittest
from unittest import mock

import testkit
import installed_apps as apps

HAVE = [("Google Chrome", "chrome"), ("Google Chrome Beta", "beta"), ("DaVinci Resolve", "resolve"), ("DaVinci Resolve Studio Manual Reader", "reader"),
        ("Visual Studio Code", "code"), ("Visual Studio 2022", "vs"), ("Blender 5.2", "blender"), ("Notepad", "notepad"), ("Notepad++", "npp")]


@mock.patch.object(apps, "refresh", lambda force=False: HAVE)
class Find(unittest.TestCase):
    def test_the_right_one(self):
        for said, want in (("chrome", "chrome"), ("Google Chrome", "chrome"), ("vs code", "code"), ("resolve", "resolve"), ("da vinci", "resolve"),
                           ("davinciresolve", "resolve"), ("blender", "blender"), ("notepad", "notepad"), ("notepad++", "npp"), ("visual studio 2022", "vs")):
            self.assertEqual((apps.find(said) or ("", ""))[1], want, said)

    def test_the_shorter_name_wins(self):
        self.assertEqual(apps.find("goog chro")[1], "chrome")

    def test_nothing_that_fits(self):
        for said in ("photoshop", "", "!!"):
            self.assertIsNone(apps.find(said), said)

    def test_names_to_offer(self):
        self.assertIn("Notepad", apps.near("Notpad"))


if __name__ == "__main__":
    unittest.main()
