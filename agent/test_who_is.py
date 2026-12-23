"""Who someone is: from the saved contacts only, never a guess."""
import unittest
from unittest import mock

import testkit
import wa_tools as wa

PEOPLE = {"1": {"id": "1", "name": "Asha Kumar", "numbers": ["+91 90000 00001"], "emails": ["asha@example.com"], "relation": "cousin", "nickname": "Ashu"},
          "2": {"id": "2", "name": "Kumar", "numbers": ["9000000002"]}, "3": {"id": "3", "name": "Old Kumar", "removed": True}}


class WhoIs(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(wa, "_CONTACTS", {k: dict(v) for k, v in PEOPLE.items()})
        patch.start()
        self.addCleanup(patch.stop)

    def test_by_number(self):
        said = wa.who_is("090000-00001")
        for part in ("Asha Kumar", "cousin", "nickname: Ashu", "asha@example.com"):
            self.assertIn(part, said)

    def test_an_unknown_number_is_not_guessed(self):
        self.assertIn("Don't guess", wa.who_is("9111111111"))

    def test_by_nickname_and_several(self):
        self.assertIn("Asha Kumar", wa.who_is("ashu"))
        said = wa.who_is("kumar")
        self.assertIn("2 contacts match", said)
        self.assertNotIn("Old Kumar", said)

    def test_described_for_a_message(self):
        self.assertEqual(wa.describe("9000000001"), "Asha Kumar (cousin, you call them Ashu)")
        self.assertEqual(wa.describe("Kumar"), "Kumar")
        self.assertEqual(wa.describe("Stranger"), "Stranger")

    def test_remembering_needs_the_exact_name(self):
        testkit.account().collection("contacts").document("2").set(PEOPLE["2"])
        self.assertIn("No contact saved exactly", wa.remember_contact("Kum", relation="friend"))
        self.assertIn("Remembered: Kumar", wa.remember_contact("Kumar", nickname="Kums"))
        self.assertEqual(testkit.account().collection("contacts").document("2").get().get("nickname"), "Kums")


if __name__ == "__main__":
    unittest.main()
