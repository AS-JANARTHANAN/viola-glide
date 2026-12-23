""""Remember for Blender: ...": kept, shown and forgotten by a sentence."""
import unittest
from unittest import mock

import testkit
import my_notes
import paths


class Notes(unittest.TestCase):
    def setUp(self):
        paths.data(my_notes.FILE).unlink(missing_ok=True)

    def test_kept_shown_forgotten(self):
        self.assertIn("Noted for Blender", my_notes.answer("Remember for Blender: I like dark scenes."))
        self.assertIn("blender: I like dark scenes", my_notes.answer("show my notes"))
        self.assertIn("dark scenes", my_notes.answer("show my notes for Blender"))
        self.assertIn("no notes", my_notes.answer("show my notes for Paint"))
        self.assertIn("Forgot", my_notes.answer("forget my notes for blender"))
        self.assertIn("There are no notes for blender", my_notes.answer("forget my notes for blender"))

    def test_the_same_note_is_kept_once(self):
        for note in ("dark scenes", "Dark Scenes"):
            my_notes.answer(f"remember for blender: {note}")
        self.assertEqual(my_notes.of({"pkg": "blender.exe"}), ["Dark Scenes"])

    def test_only_the_newest_few(self):
        for i in range(my_notes.MOST + 2):
            my_notes.answer(f"remember for blender: wish {i}")
        self.assertEqual(my_notes.of({"pkg": "blender.exe"}), [f"wish {i}" for i in range(2, my_notes.MOST + 2)])

    def test_other_sentences_are_left_alone(self):
        for said in ("open blender", "make a note in notepad", "remember my birthday", ""):
            self.assertIsNone(my_notes.answer(said), said)
            self.assertFalse(my_notes.about(said), said)

    def test_enough_apps(self):
        with mock.patch.object(my_notes, "APPS", 1):
            my_notes.answer("remember for blender: dark")
            self.assertIn("already", my_notes.answer("remember for paint: light"))


if __name__ == "__main__":
    unittest.main()
