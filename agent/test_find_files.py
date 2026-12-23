"""Finding files on the laptop: what is asked for, how the list reads, and an honest answer when it is off."""
import unittest
from unittest import mock

import testkit
import assistant_tools as at
import devices

FOUND = {"ok": True, "searched": ["Downloads", "Documents"], "candidates": [
    {"n": 1, "name": "deck.pdf", "folder": "Downloads", "size": 3 * 1048576, "modified_text": "today", "path": "C:/d/deck.pdf"},
    {"n": 2, "name": "deck", "folder": "Documents", "size": 0, "modified_text": "Monday", "path": "C:/x/deck", "remote": "acme/deck"},
    {"n": 3, "name": "a.txt", "folder": "Documents", "size": 10, "modified_text": "Monday", "path": "C:/x/a.txt"}]}


class Find(unittest.TestCase):
    def setUp(self):
        testkit.wipe("config")

    def ask(self, answer, **kw):
        with mock.patch.object(devices, "run_on_laptop", return_value=answer) as self.run_it:
            return at.find_files("deck", **kw)

    def test_the_list(self):
        said = self.ask(FOUND)
        for part in ("Downloads → Documents", "3.0 MB", "| folder |", "1 KB", "git acme/deck", "let him choose"):
            self.assertIn(part, said)

    def test_one_match_needs_no_choice(self):
        self.assertNotIn("Several match", self.ask({**FOUND, "candidates": FOUND["candidates"][:1]}))

    def test_nothing(self):
        self.assertIn("No match for 'deck'", self.ask({"ok": True, "searched": ["Downloads"], "candidates": []}))

    def test_folders_used_before_are_searched_first(self):
        at._remember_place("C:/work/plan/a.txt")
        self.ask(FOUND, kind="pdf")
        sent = self.run_it.call_args[0][1]
        self.assertEqual([p.replace("\\", "/") for p in sent["prefer"]], ["C:/work/plan"])
        self.assertEqual(sent["kind"], "pdf")

    def test_the_last_list_is_kept(self):
        self.ask(FOUND)
        kept = testkit.account().collection("config").document("last_files").get().to_dict()
        self.assertEqual(len(kept["candidates"]), 3)

    def test_asleep_is_not_an_error(self):
        said = self.ask({"ok": False, "offline": True, "error": "sleeping"})
        self.assertTrue(said.startswith(at.LAPTOP_DOWN))
        self.assertEqual(self.ask({"ok": False, "error": "disk full"}), "Couldn't search the laptop: disk full")


if __name__ == "__main__":
    unittest.main()
