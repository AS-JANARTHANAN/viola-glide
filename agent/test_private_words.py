"""What is blacked out before anything is kept: codes, passwords, keys, long numbers and private links."""
import unittest

import testkit
import file_memory as fm


class Clean(unittest.TestCase):
    def test_gone(self):
        for text, secret in (("your OTP is 482913", "482913"), ("482913 is your verification code", "482913"), ("password: hunter2 ok", "hunter2"),
                             ("api_key = abc123", "abc123"), ("key sk-" + "a" * 20, "a" * 20), ("see https://example.com/x?token=99", "99"), ("கடவுச்சொல் 1234", "1234")):
            self.assertNotIn(secret, fm.clean(text), text)

    def test_long_numbers_keep_four_digits(self):
        self.assertEqual(fm.clean("card 4111 1111 1111 1111 end"), "card ••••1111 end")

    def test_everyday_words_stay(self):
        for text in ("The bill is Rs 1,250 due on 12 March", "Meeting at 10:30 in room 204", "https://example.com/page"):
            self.assertEqual(fm.clean(text), text)

    def test_cut_and_empty(self):
        self.assertEqual(len(fm.clean("x" * 50, 10)), 10)
        self.assertEqual(fm.clean(None), "")

    def test_a_cut_never_breaks_a_tamil_letter(self):
        self.assertEqual(fm.limit("அஆ", 4), "அ")


if __name__ == "__main__":
    unittest.main()
