"""When a spoken sentence is over: later while more is to come, at once for a short command."""
import unittest

import testkit
import hear


class End(unittest.TestCase):
    def test_more_is_to_come(self):
        self.assertFalse(hear.over("open chrome and", 1.0, 1.0))
        self.assertTrue(hear.over("open chrome and", 1.7, 1.0))
        self.assertFalse(hear.over("close everything except chrome", 1.0, 1.0))
        self.assertTrue(hear.over("close everything except chrome", 1.5, 1.0))

    def test_finished(self):
        self.assertTrue(hear.over("Make it a little warmer.", 0.35, 0.0))
        self.assertFalse(hear.over("make it a little warmer", 0.35, 1.0))
        self.assertFalse(hear.over("make it a little warmer", 0.8, 0.1), "its words are still changing")
        self.assertTrue(hear.over("make it a little warmer", 0.8, 0.4))

    def test_words_from_this_pc(self):
        self.assertTrue(hear.over("open chrome", 0.5, 0.0, own=True))
        self.assertFalse(hear.over("make it a little warmer", 0.5, 0.0, own=True))


if __name__ == "__main__":
    unittest.main()
