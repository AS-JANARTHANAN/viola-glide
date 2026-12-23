"""The words a talk is remembered by: English, Tanglish and Tamil, without the filler."""
import unittest

import testkit
import memory


class Words(unittest.TestCase):
    def test_filler_is_left_out(self):
        self.assertEqual(memory.keywords("please tell me about the invoice"), ["invoice"])
        self.assertEqual(memory.keywords("enna panna"), [])

    def test_short_names_count(self):
        self.assertIn("hp", memory.keywords("the HP laptop"))

    def test_tamil(self):
        self.assertIn("மின்சாரம்", " ".join(memory.keywords("மின்சாரம் பில்")))

    def test_each_word_once_in_order(self):
        words = memory.keywords("Acme deck", "deck for acme and globex")
        self.assertEqual([w for w in words if w in ("acme", "deck", "globex")], ["acme", "deck", "globex"])

    def test_nothing(self):
        self.assertEqual(memory.keywords("", None), [])


if __name__ == "__main__":
    unittest.main()
