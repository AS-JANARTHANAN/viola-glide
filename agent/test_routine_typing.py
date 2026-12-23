"""Typing on the page that is open is everyday work; sending, reading chats and pressing buttons is not."""
import unittest
from unittest import mock

import testkit
import os

import wa_tools as wa


class Routine(unittest.TestCase):
    def test_typing(self):
        for what in ("type hello", "add a line", "undo", "replace this word", "write the title", "இதை டைப் பண்ணு"):
            self.assertTrue(wa.routine(what), what)
        for what in ("type hello and send it", "read my chats", "click save", "open the page", "", None):
            self.assertFalse(wa.routine(what), what)

    def test_the_words_to_be_typed_do_not_count(self):
        self.assertTrue(wa.routine('type "please send the money"'))
        self.assertTrue(wa.routine("type “delete everything”"))

    def test_presses_only_where_the_laptop_is_free(self):
        self.assertFalse(wa.laptop_touch("click the next page"))
        with mock.patch.dict(os.environ, VIOLA_LAPTOP_AUTH="0"):
            self.assertTrue(wa.laptop_touch("click the next page"))
            for what in ("click send", "tap delete", "press buy", "scroll the phone", "read it"):
                self.assertFalse(wa.laptop_touch(what), what)


if __name__ == "__main__":
    unittest.main()
