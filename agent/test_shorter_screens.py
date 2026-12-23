"""The phone's screen with fewer words for the model: nothing twice, nothing empty, and it says when there is more."""
import unittest

import testkit
import screen_agent as sa


class Shorter(unittest.TestCase):
    def test_no_repeats(self):
        self.assertEqual(sa.compact("1 [button] Steam Steam\n2 [text] Steam\n3 [button]\n4 [field]\n5 [text] Hello"), "1 [button] Steam\n4 [field]\n5 [text] Hello")

    def test_the_numbers_stay_what_they_were(self):
        self.assertEqual(sa.compact("17 [button] Buy").split()[0], "17")

    def test_long_ones_are_cut_and_say_so(self):
        got = sa.compact("\n".join(f"{i} [text] Row {i}" for i in range(200)), max_lines=10).splitlines()
        self.assertEqual((len(got), got[-1]), (11, "(more below: scroll)"))
        self.assertLessEqual(len(sa.compact("1 [text] " + "x" * 500)), 80)


if __name__ == "__main__":
    unittest.main()
