"""The settings of the assistant: greeting by the hour, no name when none is set, and hints without blanks."""
import unittest
from unittest import mock

import testkit
import persona


class Persona(unittest.TestCase):
    def test_borders_of_the_day(self):
        said = {h: persona.greeting(h) for h in (4.9, 5, 11.9, 12, 16.4, 16.5, 23)}
        self.assertEqual(said[5], said[11.9])
        self.assertEqual(said[12], said[16.4])
        self.assertEqual(said[16.5], said[4.9])
        self.assertEqual(len(set(said.values())), 3)

    def test_no_comma_without_a_name(self):
        with mock.patch.object(persona, "ADDRESS", ""):
            self.assertNotIn(",", persona.greeting(9))
        with mock.patch.object(persona, "ADDRESS", "Boss"):
            self.assertTrue(persona.greeting(9).endswith(", Boss"))

    def test_lists(self):
        with mock.patch.dict(persona._settings, words=[" Glide ", "", "Viola"]):
            self.assertEqual(persona._strings("words"), ["Glide", "Viola"])
        with mock.patch.dict(persona._settings, words="Glide"), self.assertRaises(ValueError):
            persona._strings("words")
        self.assertEqual(persona._strings("not there"), [])

    def test_the_assistant_has_a_name(self):
        self.assertTrue(persona.ASSISTANT)
        self.assertIn(persona.ASSISTANT, persona.IDENTITY)
        self.assertIn(persona.ASSISTANT, persona.VOCABULARY)


if __name__ == "__main__":
    unittest.main()
