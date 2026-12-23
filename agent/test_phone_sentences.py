"""A sentence with several phone commands is cut into its parts, in order."""
import unittest

import testkit
import phone_quick as pq


class Sentences(unittest.TestCase):
    def test_parts(self):
        self.assertEqual(pq.parts("Open Edits, create a new project and choose file number 1, 2 and 3"),
                         ["Open Edits", "create a new project", "choose file number 1, 2 and 3"])
        self.assertEqual(pq.parts("open Edits then play"), ["open Edits", "play"])

    def test_one_stays_one(self):
        for said in ("choose file 1, 2 and 6", "message mum and dad", "play"):
            self.assertEqual(pq.parts(said), [said])

    def test_plain_ones_need_no_model(self):
        self.assertTrue(pq.plain("create a new project"))
        self.assertTrue(pq.plain("open Edits"))
        self.assertFalse(pq.plain("rename the new project to holiday"))
        self.assertFalse(pq.plain("what is on my screen"))


if __name__ == "__main__":
    unittest.main()
