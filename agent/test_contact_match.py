"""Is this the person who was meant? Names and phone numbers in any spelling, and never a name hidden inside another."""
import unittest

import testkit
import wa_tools as wa


class Match(unittest.TestCase):
    def test_same_number_in_any_form(self):
        for a, b in (("+91 90000 00001", "9000000001"), ("09000000001", "90000-00001")):
            self.assertEqual(wa._norm(a), wa._norm(b))

    def test_names(self):
        for said, names, same in (("Ravi", ["Ravi Kumar"], True), ("Ravi Kumar", ["Ravi"], True), ("ravi-kumar", ["Ravi Kumar"], True),
                                  ("Vi", ["Vijay"], False), ("Kumar", ["Ravi Kumar"], False), ("Ravi", ["Asha"], False), ("Ravi", [], False)):
            self.assertEqual(wa._matches_contact(said, names), same, (said, names))


if __name__ == "__main__":
    unittest.main()
