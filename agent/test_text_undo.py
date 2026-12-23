"""Undo puts back exactly what Glide changed, and never over something the user wrote since."""
import unittest

import testkit
import types

import screen_text as st


class Box:
    """A text field that holds its value itself."""
    ControlType = 50004

    def __init__(self, text=""):
        self.v = types.SimpleNamespace(Value=text, IsReadOnly=False, SetValue=self.put)

    def put(self, text, waitTime=0):  # noqa: N803
        self.v.Value = text

    def GetValuePattern(self):  # noqa: N802
        return self.v


class Undo(unittest.TestCase):
    def setUp(self):
        self.box = Box("Dear team")
        self.ed = st.Editor(types.SimpleNamespace(mode="background", target=1, slower=lambda: False), None, None)

    def test_there_and_back(self):
        self.assertIsNone(self.ed.edit(self.box, "append", "hello"))
        self.assertEqual(self.box.v.Value, "Dear team hello")
        self.assertEqual(self.ed.step(True), "undo: append")
        self.assertEqual(self.box.v.Value, "Dear team")
        self.assertEqual(self.ed.step(False), "redo: append")
        self.assertEqual(self.box.v.Value, "Dear team hello")

    def test_his_own_words_stay(self):
        self.ed.edit(self.box, "append", "hello")
        self.box.v.Value += " from me"
        self.ed.step(True)
        self.assertEqual(self.box.v.Value, "Dear team from me")

    def test_left_alone_when_it_is_gone(self):
        self.ed.edit(self.box, "append", "hello")
        self.box.v.Value = "something else"
        self.assertTrue(self.ed.step(True).startswith("Refused"))
        self.assertEqual(self.box.v.Value, "something else")

    def test_nothing_to_undo(self):
        self.assertTrue(self.ed.step(True).startswith("Refused"))
        self.ed.edit(self.box, "append", "hello")
        self.ed.forget()
        self.assertTrue(self.ed.step(True).startswith("Refused"))

    def test_only_the_last_ones_are_kept(self):
        for i in range(st.LIMIT + 5):
            self.ed.remember(st.Change(str(i)))
        self.assertEqual((len(self.ed.done), self.ed.done[0].what), (st.LIMIT, "5"))


if __name__ == "__main__":
    unittest.main()
