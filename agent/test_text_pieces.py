"""What changed between two texts, and the space between two words."""
import unittest

import testkit
import screen_text as st


class Pieces(unittest.TestCase):
    def test_only_the_difference(self):
        for a, b, want in (("abc", "abXc", (2, "", "X")), ("abXc", "abc", (2, "X", "")), ("one two", "one six", (4, "two", "six")), ("same", "same", (4, "", "")), ("", "new", (0, "", "new")),
                           ("aa", "aaa", (2, "", "a"))):
            at, gone, new = st.splice(a, b)
            self.assertEqual((at, gone, new), want, (a, b))
            self.assertEqual(a[:at] + new + a[at + len(gone):], b)

    def test_a_space_where_one_is_missing(self):
        for before, text, want in (("Dear team,", "hello", " hello"), ("Hello", "world", " world"), ("Hello ", "world", "world"), ("Hello", ", world", ", world"), ("", "Hi", "Hi"), ("(", "a", "a")):
            self.assertEqual(st.spaced(before, text), want, (before, text))

    def test_the_same_text_whatever_the_app_calls_a_line_end(self):
        self.assertEqual(st.norm("a\r\nb\u00a0c\r"), "a\nb c")
        self.assertEqual(st.norm(None), "")
        self.assertEqual(st.flat("\u201cthat\u2019s\u201d \u2014"), '"that\'s" -')


if __name__ == "__main__":
    unittest.main()
