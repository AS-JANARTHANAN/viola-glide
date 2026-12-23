"""Replace, delete and append touch only what was named; anything unclear is refused."""
import unittest

import testkit
import types

import screen_text as st
from test_text_undo import Box


class Changes(unittest.TestCase):
    def setUp(self):
        self.box = Box("Meet at five on Monday")
        self.ed = st.Editor(types.SimpleNamespace(mode="background", target=1, slower=lambda: False), None, None)

    def test_replace_and_delete(self):
        self.assertIsNone(self.ed.edit(self.box, "replace", "six", old="five"))
        self.assertEqual(self.box.v.Value, "Meet at six on Monday")
        self.assertIsNone(self.ed.edit(self.box, "delete", "", old=" on Monday"))
        self.assertEqual(self.box.v.Value, "Meet at six")
        self.assertIsNone(self.ed.edit(self.box, "replace_all", "New"))
        self.assertEqual(self.box.v.Value, "New")

    def test_refused_and_untouched(self):
        for how, text, old in (("replace", "x", "seven"), ("replace", "x", ""), ("delete", "", ""), ("shuffle", "x", "")):
            self.assertTrue(self.ed.edit(self.box, how, text, old).startswith("Refused"), how)
        self.box.v.IsReadOnly = True
        self.assertTrue(self.ed.edit(self.box, "append", "x").startswith("Refused"))
        self.assertEqual(self.box.v.Value, "Meet at five on Monday")


if __name__ == "__main__":
    unittest.main()
