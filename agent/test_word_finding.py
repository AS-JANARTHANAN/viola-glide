"""The words that shall go: found exactly, else in any case, the last ones when they are there twice."""
import unittest

import testkit
import screen_text as st


class Find(unittest.TestCase):
    def test_find(self):
        self.assertEqual(st.Editor._find("one two one", "one"), (8, "one"))
        self.assertEqual(st.Editor._find("Hello World", "world"), (6, "World"))
        self.assertIn("nothing was changed", st.Editor._find("Hello", "bye"))

    def test_words_that_arrived_wrong(self):
        self.assertTrue(st.Editor._mixed_up("", "hxyzq", "hello"))
        self.assertFalse(st.Editor._mixed_up("", "Hello", "hello"), "a capital by the app is no mistake")
        self.assertFalse(st.Editor._mixed_up("", "hello and more", "hello"))
        self.assertFalse(st.Editor._mixed_up("a", "a", "hello"))


if __name__ == "__main__":
    unittest.main()
