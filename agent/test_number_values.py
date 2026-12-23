""""+=5", "50%" and small sums as the number that is meant. Nothing else is worked out."""
import unittest

import testkit
import number_box as nb


class Values(unittest.TestCase):
    def test_numbers(self):
        for said, now, want in (("0.05", None, 0.05), ("-3", 1.0, -3.0), ("50%", None, 50.0), ("0,5", None, 0.5), ("+=0.1", 0.2, 0.3), ("-=2", 5.0, 3.0),
                                ("50+(0.42-0.5)*23.4", None, 48.128), ("10/4", None, 2.5)):
            self.assertEqual(nb.wanted(said, now), want, said)

    def test_not_a_number(self):
        for said, now in (("much", None), ("", None), ("+=1", None), ("1/0", None), ("2**99", None), ("9999999999", None), ("print(1)", None), ("True", None), ("'a'", None)):
            self.assertIsNone(nb.wanted(said, now), said)


if __name__ == "__main__":
    unittest.main()
