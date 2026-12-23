"""The memory for icons stays small: the oldest go first."""
import unittest
from unittest import mock

import testkit
import icons


class Limit(unittest.TestCase):
    def test_the_oldest_go(self):
        with mock.patch.object(icons, "MOST", 3):
            for i in range(5):
                icons.learn("app", f"word{i}", (1, 1), "")
        self.assertEqual([k.partition("|")[2] for k in icons._load()], ["word2", "word3", "word4"])

    def test_used_again_counts_as_new(self):
        with mock.patch.object(icons, "MOST", 2):
            for word in ("a", "b", "a", "c"):
                icons.learn("app2", word, (1, 1), "")
        self.assertEqual([k.partition("|")[2] for k in icons._load()], ["a", "c"])


if __name__ == "__main__":
    unittest.main()
