"""A soft light over a face: the values that put its circle in the right place and size."""
import unittest

import testkit
import number_box as nb

VIDEO = (0, 0, 1920, 1080)


class Circle(unittest.TestCase):
    def test_the_middle_is_fifty(self):
        self.assertEqual(nb.place("resolve.exe", VIDEO, 960, 540), {"Pan": 50.0, "Tilt": 50.0})

    def test_right_and_up(self):
        got = nb.place("resolve.exe", VIDEO, 1920, 0)
        self.assertGreater(got["Pan"], 50)
        self.assertGreater(got["Tilt"], 50)

    def test_other_programs_have_no_such_boxes(self):
        self.assertEqual(nb.place("other.exe", VIDEO, 1, 1), {})

    def test_a_cheek_is_smaller_and_beside_the_middle(self):
        face = (860, 390, 1060, 690)
        whole, left, right = (nb.on_face("resolve.exe", VIDEO, face, s) for s in ("", "left", "right"))
        self.assertLess(left["Pan"], whole["Pan"])
        self.assertGreater(right["Pan"], whole["Pan"])
        self.assertLess(left["Size"], whole["Size"])

    def test_the_size_keeps_within_what_the_box_takes(self):
        self.assertEqual(nb.on_face("resolve.exe", VIDEO, (900, 500, 904, 506))["Size"], 20)
        self.assertEqual(nb.on_face("resolve.exe", VIDEO, (0, 0, 1900, 1900))["Size"], 75)


if __name__ == "__main__":
    unittest.main()
