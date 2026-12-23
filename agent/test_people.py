"""People the user knows: learned bit by bit, found by name or nickname, forgotten when removed."""
import unittest

import testkit
import tools


class People(unittest.TestCase):
    def setUp(self):
        testkit.wipe("people")

    def test_says_what_is_still_unknown(self):
        said = tools.save_person("Asha", relation="cousin", native="Salem")
        self.assertIn("Saved Asha.", said)
        self.assertIn("birthday", said)
        self.assertNotIn("home town", said)

    def test_a_second_talk_adds_and_keeps(self):
        tools.save_person("Asha", relation="cousin", details="plays chess")
        tools.save_person("asha", birthday="14 March", details="has a dog")
        found = tools.find_person("ASHA")
        for part in ("Asha (", "cousin", "14 March", "plays chess; has a dog"):
            self.assertIn(part, found)
        self.assertEqual(len(tools._all_people()), 1)

    def test_found_by_nickname(self):
        tools.save_person("Balamurugan", nickname="Bala")
        self.assertIn("Balamurugan", tools.find_person("bala"))

    def test_unknown(self):
        self.assertIn("don't know anyone", tools.find_person("Nobody"))
        self.assertEqual(tools.people_summary(), "nobody yet")

    def test_removed_means_gone_and_starts_fresh(self):
        tools.save_person("Asha", native="Salem")
        testkit.account().collection("people").document("asha").update({"removed": True})
        self.assertIn("don't know anyone", tools.find_person("Asha"))
        tools.save_person("Asha", relation="friend")
        self.assertNotIn("Salem", tools.find_person("Asha"))


if __name__ == "__main__":
    unittest.main()
