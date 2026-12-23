""""Save this folder as X" and "open X": saved by name, opened by part of it, listed when unknown."""
import unittest
from unittest import mock

import testkit
import assistant_tools as at
import devices


class Places(unittest.TestCase):
    def setUp(self):
        testkit.wipe("config")

    def laptop(self, **answer):
        return mock.patch.object(devices, "run_on_laptop", return_value={"ok": True, **answer})

    def test_a_folder(self):
        with self.laptop(path="C:/work/cv"):
            self.assertEqual(at.remember_laptop_place("CV folder"), "Saved 'CV folder' -> C:/work/cv.")
        with self.laptop() as run:
            self.assertEqual(at.open_laptop_place("cv"), "Opened 'CV folder' on his laptop.")
        run.assert_called_once_with("open_path", {"path": "C:/work/cv"}, timeout=30)

    def test_a_page(self):
        with self.laptop(url="https://example.com/docs"):
            at.remember_laptop_place("docs")
        with self.laptop() as run:
            at.open_laptop_place("docs")
        self.assertEqual(run.call_args[0][0], "open_url")

    def test_nothing_open_or_no_name(self):
        with self.laptop():
            self.assertIn("Nothing to save", at.remember_laptop_place("x"))
            self.assertIn("What name", at.remember_laptop_place("  "))

    def test_unknown_lists_the_known(self):
        self.assertIn("none yet", at.open_laptop_place("x"))
        with self.laptop(path="C:/a"):
            at.remember_laptop_place("bills")
        self.assertIn("Saved: bills", at.open_laptop_place("music"))

    def test_recent_folders_newest_first_no_repeats_at_most_15(self):
        for i in range(20):
            at._remember_place(f"C:/f{i}/a.txt")
        at._remember_place("c:/F19/b.txt")
        places = [p.replace("\\", "/").lower() for p in at._places()]
        self.assertEqual(places[:2], ["c:/f19", "c:/f18"])
        self.assertEqual(len(places), 15)


if __name__ == "__main__":
    unittest.main()
