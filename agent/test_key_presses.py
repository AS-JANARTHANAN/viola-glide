"""Which keys Glide presses, and which never."""
import unittest

import testkit
import laptop_screen as ls


class Presses(unittest.TestCase):
    def test_written_for_windows(self):
        for keys, want in (("ctrl+shift+z", "{Ctrl}{Shift}z"), ("Space", "{Space}"), ("ctrl++", "{Ctrl}{Add}"), ("F5", "{F5}"), ("ctrl + s", "{Ctrl}s"), ("+", "{Add}"), ("a", "a")):
            self.assertEqual(ls.key_sequence(keys), want, keys)

    def test_never(self):
        for keys in ("alt+f4", "Ctrl+Alt+Delete", "win+r", "shift+delete", "ctrl+shift+n", "f12", "", "hello", "ctrl+", "{"):
            self.assertTrue(ls.key_sequence(keys).startswith("Refused"), keys)


if __name__ == "__main__":
    unittest.main()
