""""Choose file number 1, 2 and 6": the numbers, also as words, in Tamil, and when "for" was heard for "four"."""
import unittest

import testkit
import phone_quick as pq


class Numbers(unittest.TestCase):
    def test_numbers(self):
        for said, want in (("file number 1 2 and 6", [1, 2, 6]), ("the third one", [3, 1]), ("first and second", [1, 2]), ("rendu", [2]), ("மூணு", [3]), ("2 2 2", [2]), ("the video", [])):
            self.assertEqual(pq.numbers(said), want, said)

    def test_misheard_ones(self):
        for said, want in (("select for five and six", [4, 5, 6]), ("choose to and three", [2, 3]), ("the third one", [3])):
            self.assertEqual(pq.numbers(pq._alike(said)), want, said)

    def test_an_ordinary_for_stays(self):
        self.assertEqual(pq._alike("look for the video"), "look for the video")


if __name__ == "__main__":
    unittest.main()
