""""Text Ravi": one Ravi is taken, two are asked about once, and the answer is remembered."""
import unittest
from unittest import mock

import testkit
import wa_tools as wa

RAVIS = [{"name": "Ravi", "number": "9000000001"}, {"name": "Ravi Office", "number": "9000000002"}]


class Choice(unittest.TestCase):
    def setUp(self):
        testkit.wipe("config")
        wa._last_ambiguous.clear()

    def among(self, *people):
        return mock.patch.object(wa, "find_contacts", side_effect=lambda q: [p for p in people if wa._norm(q) in wa._norm(p["name"])])

    def test_a_number_needs_no_contact(self):
        self.assertEqual(wa.resolve_contact("90000 00001"), ({"name": "90000 00001", "number": "90000 00001"}, ""))

    def test_the_only_one(self):
        with self.among({"name": "Asha", "number": "1"}, *RAVIS):
            self.assertEqual(wa.resolve_contact("asha")[0]["name"], "Asha")

    def test_two_are_asked_about_and_then_remembered(self):
        with self.among(*RAVIS):
            who, question = wa.resolve_contact("ravi")
            self.assertIsNone(who)
            self.assertIn("AMBIGUOUS: 2", question)
            self.assertIn("…0002", question)
            self.assertNotIn("9000000002", question)
            self.assertEqual(wa.resolve_contact("Ravi Office")[0]["name"], "Ravi Office")
            wa._contacts_doc().set({"ravi": "Ravi Office"}, merge=True)
            self.assertEqual(wa.resolve_contact("ravi")[0]["name"], "Ravi Office")

    def test_a_close_spelling_of_a_full_name(self):
        with self.among({"name": "Ravi Kumaran", "number": "1"}):
            self.assertEqual(wa.resolve_contact("Ravi Kumarn")[0]["name"], "Ravi Kumaran")

    def test_nobody(self):
        with self.among():
            self.assertIn("No contact called 'Zed'", wa.resolve_contact("Zed")[1])

    def test_the_phone_is_silent(self):
        with mock.patch.object(wa, "find_contacts", side_effect=RuntimeError("the phone didn't respond")):
            self.assertIn("didn't respond", wa.resolve_contact("Asha")[1])


if __name__ == "__main__":
    unittest.main()
