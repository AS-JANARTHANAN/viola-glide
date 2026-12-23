"""A program's shortcuts, read from its own menus and used the next time."""
import unittest

import testkit
import app_keys


class Keys(unittest.TestCase):
    def test_name_and_keys(self):
        for given, want in ((("Save\tCtrl+S",), ("Save", "ctrl+s")), (("Save   Ctrl+Shift+S",), ("Save", "ctrl+shift+s")), (("Cut", "Ctrl + X"), ("Cut", "ctrl+x")),
                            (("Color", "", "Ctrl+4"), ("Color", "ctrl+4")), (("File", "", "F"), ("File", "")), (("Play F5",), ("Play", "f5")),
                            (("Two words",), ("Two words", "")), (("Odd", "press hard"), ("Odd", ""))):
            self.assertEqual(app_keys.keys_of(*given), want, given)

    def test_learned_and_the_fitting_ones_first(self):
        app_keys.learn("App.exe", {"Save As...": "ctrl+shift+s", "Split Clip": "ctrl+b", "File": "alt+f", "X": "x", "No keys": ""})
        self.assertEqual(app_keys.of("app.exe", "split the clip here"), "Split Clip = ctrl+b, Save As = ctrl+shift+s")
        self.assertEqual(app_keys.of("app.exe", "save", most=1), "Save As = ctrl+shift+s")
        self.assertEqual(app_keys.of("unknown.exe", "save"), "")

    def test_kept_for_the_next_start(self):
        app_keys.learn("kept.exe", {"Render": "f12"})
        app_keys._seen.clear()
        self.assertEqual(app_keys.of("kept.exe", ""), "Render = f12")


if __name__ == "__main__":
    unittest.main()
