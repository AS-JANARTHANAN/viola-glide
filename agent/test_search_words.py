"""The words a file is found by: "current bill" also finds the electricity receipt."""
import unittest

import testkit
import file_memory as fm


class Words(unittest.TestCase):
    def test_other_names_for_the_same(self):
        self.assertIn("electricity", fm.words("minsaaram"))
        self.assertIn("bill", fm.words("the receipt"))
        self.assertIn("amount", fm.words("evlo"))

    def test_numbers_with_commas(self):
        self.assertIn("1250", fm.words("Rs 1,250"))

    def test_each_once_without_filler(self):
        got = fm.words("the bill and the bill")
        self.assertEqual(got.count("bill"), 1)
        self.assertNotIn("the", got)
        self.assertEqual(fm.words(""), [])


if __name__ == "__main__":
    unittest.main()
