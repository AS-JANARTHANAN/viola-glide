"""The index of files on this PC: found by content, by what was done with them, pinned, and really forgotten."""
import unittest

import testkit
import file_memory as fm


class Index(unittest.TestCase):
    def setUp(self):
        self.index = fm.Index(testkit.DATA / f"{self._testMethodName}.db")
        self.addCleanup(self.index.close)

    def add(self, text, name, **kw):
        card, known = self.index.remember(text.encode(), "text/plain", name, "pc", name + str(kw), **kw)
        return card

    def test_found_by_what_is_in_it(self):
        self.add("The electricity bill of March is 900 rupees", "march.txt")
        self.add("Holiday plan for Goa", "plan.txt")
        got = self.index.find("current bill")
        self.assertEqual([c["name"] for c in got], ["march.txt"])
        self.assertTrue(got[0]["match"].startswith("Text: "))
        self.assertEqual(self.index.find("zebra"), [])
        self.assertEqual(self.index.find("the and of"), [])

    def test_found_by_what_was_done(self):
        card = self.add("Holiday plan", "plan.txt")
        self.index.record(card["sha256"], "t1", "Sent to the travel office", "answered")
        got = self.index.find("travel office")[0]
        self.assertEqual((got["what_we_did"], got["result"]), ("Sent to the travel office", "answered"))

    def test_pinned_comes_first(self):
        old = self.add("one", "one.txt", now=100)
        self.add("two", "two.txt", now=200)
        self.assertEqual(self.index.find()[0]["name"], "two.txt")
        self.index.pin(old["sha256"])
        self.assertEqual(self.index.find()[0]["name"], "one.txt")
        with self.assertRaises(KeyError):
            self.index.pin("nothing")

    def test_forgotten_everywhere(self):
        card = self.add("The electricity bill", "march.txt")
        self.index.forget_local(card["sha256"])
        self.assertIsNone(self.index.card(card["sha256"]))
        self.assertEqual(self.index.find("bill"), [])

    def test_unknown_kinds_are_refused(self):
        with self.assertRaises(ValueError):
            self.index.remember(b"x", "application/x-thing", "a.bin", "pc", "e")
        with self.assertRaises(ValueError):
            self.index.remember(b"", "text/plain", "a.txt", "pc", "e")


if __name__ == "__main__":
    unittest.main()
