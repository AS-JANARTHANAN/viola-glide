"""Where the data lies: in the user's own folder, never inside the program's."""
import unittest
from unittest import mock

import testkit
import os
from pathlib import Path

import store
from store import local


class Place(unittest.TestCase):
    def test_never_in_the_program_folder(self):
        inside = Path(local.__file__).resolve().parents[2] / "viola.db"
        with self.assertRaises(ValueError):
            local._database_path(inside)

    def test_chosen_or_usual(self):
        self.assertEqual(local._database_path(testkit.DATA / "x" / "my.db").name, "my.db")
        with mock.patch.dict(os.environ):
            del os.environ["VIOLA_STORE_PATH"]
            self.assertEqual(local._database_path().name, "viola.db")
            self.assertTrue(local._database_path().parent.name.lower() == "viola")

    def test_which_store(self):
        for value, is_local in (("local", True), (" LOCAL ", True), ("", False), ("firestore", False)):
            with mock.patch.dict(os.environ, VIOLA_STORE=value):
                self.assertEqual(store.is_local(), is_local)
        with mock.patch.dict(os.environ, VIOLA_STORE="cloud"), self.assertRaises(ValueError):
            store.is_local()

    def test_two_accounts_in_two_files(self):
        a, b = local.Client(testkit.DATA / "a.db"), local.Client(testkit.DATA / "b.db")
        a.collection("x").document("1").set({"n": 1})
        self.assertFalse(b.collection("x").document("1").get().exists)


if __name__ == "__main__":
    unittest.main()
