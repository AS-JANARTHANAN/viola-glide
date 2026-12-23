"""The little numbers over a row of clips: a misread one is dropped, a missed one filled in."""
import unittest
from unittest import mock

import testkit
from PIL import Image

import drawn_text as dt


class Row(unittest.TestCase):
    def read(self, *seen):
        """seen: (x, text) in the picture, whatever size it is enlarged to."""
        def words(big, **_):
            k = big.width / 600
            return [(1, round(x * k) - 5, 0, 10, 10, t) for x, t in seen]
        with mock.patch.object(dt, "READERS", (mock.Mock(words=words),)):
            return dt.clip_numbers(Image.new("RGB", (600, 20)))

    def test_all_seen(self):
        self.assertEqual(self.read((50, "01"), (150, "02"), (250, "03")), {1: 50, 2: 150, 3: 250})

    def test_a_missed_one(self):
        self.assertEqual(self.read((50, "01"), (150, "02"), (350, "04")), {1: 50, 2: 150, 3: 250, 4: 350})

    def test_a_misread_one(self):
        self.assertNotIn(9, self.read((50, "01"), (150, "02"), (250, "09"), (350, "04"), (450, "05")))

    def test_none(self):
        self.assertEqual(self.read((50, "abc")), {})


if __name__ == "__main__":
    unittest.main()
