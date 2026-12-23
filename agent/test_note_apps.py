"""A note is only read while its own app is in front."""
import unittest

import testkit
import my_notes
import paths


class Apps(unittest.TestCase):
    def setUp(self):
        paths.data(my_notes.FILE).unlink(missing_ok=True)

    def test_by_program_name_and_by_title(self):
        my_notes.answer("remember for DaVinci Resolve: warm looks")
        my_notes.answer("remember for Chrome: big text")
        my_notes.answer("remember for Edits: fast cuts")
        self.assertEqual(my_notes.of({"pkg": "resolve.exe"}), ["warm looks"])
        self.assertEqual(my_notes.of({"pkg": "chrome.exe"}), ["big text"])
        self.assertEqual(my_notes.of({"pkg": "com.instagram.basel"}), ["fast cuts"])
        self.assertEqual(my_notes.of({"pkg": "other.exe", "screen": "Window: a page (Google Chrome)"}), ["big text"])
        self.assertEqual(my_notes.of({"pkg": "notepad.exe", "screen": "Window: chrome tips.txt (Notepad)"}), [])

    def test_the_line_for_the_model(self):
        self.assertEqual(my_notes.line({"pkg": "blender.exe"}), "")
        my_notes.answer("remember for blender: dark")
        self.assertEqual(my_notes.line({"pkg": "blender.exe"}), "The user's own wishes for this app: dark\n")


if __name__ == "__main__":
    unittest.main()
