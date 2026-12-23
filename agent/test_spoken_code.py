"""A security code said aloud: number words in English and Tamil become digits, and only the right code passes."""
import unittest
from unittest import mock

import testkit
import hashlib
import os

import tools


class SpokenCode(unittest.TestCase):
    def test_words_to_digits(self):
        for said, digits in (("nineteen twenty", "1920"), ("one nine two zero", "1920"), ("twenty one", "21"),
                             ("ஒண்ணு ரெண்டு மூணு", "123"), ("4 5 6", "456"), ("twenty 1", "201"), ("my code is seven", "7"),
                             ("hello there", ""), ("", "")):
            self.assertEqual(tools._spoken_to_digits(said), digits, said)

    def test_without_a_stored_code_nothing_passes(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("VIOLA_SECURITY_CODE_HASH", None)
            self.assertFalse(tools.check_code("1920"))
            self.assertFalse(tools.check_code(""))

    def test_right_and_wrong(self):
        stored = "salt:" + hashlib.sha256(b"salt1920").hexdigest()
        with mock.patch.dict(os.environ, VIOLA_SECURITY_CODE_HASH=stored):
            for good in ("1920", "19 20", "nineteen twenty", "it is 1-9-2-0"):
                self.assertTrue(tools.check_code(good), good)
            for bad in ("1921", "", "192", "nineteen", "twenty nineteen"):
                self.assertFalse(tools.check_code(bad), bad)


if __name__ == "__main__":
    unittest.main()
