"""Projects and their repositories, also answered from the last look when the laptop is off."""
import unittest
from unittest import mock

import testkit
import assistant_tools as at
import devices


class Projects(unittest.TestCase):
    def setUp(self):
        testkit.account().collection("config").document("projects").set({"projects": [
            {"name": "Acme Shop", "path": "C:/code/acme-shop", "remote": "https://github.com/acme/shop.git"},
            {"name": "notes", "path": "C:/code/notes"}]})

    def test_owner(self):
        for url, said in (("https://github.com/acme/shop.git", "owner acme, repo shop"), ("git@github.com:acme/shop.git", "owner acme, repo shop"),
                          ("nowhere", "nowhere"), ("", "")):
            self.assertEqual(at._owner(url), said)

    def test_list_and_filter(self):
        self.assertIn("(not a git repo)", at.list_projects())
        self.assertNotIn("notes", at.list_projects("acme-SHOP"))
        self.assertIn("No known project matching 'zzz'", at.list_projects("zzz"))

    def test_live_answer(self):
        with mock.patch.object(devices, "run_on_laptop", return_value={
                "ok": True, "git": True, "project": "shop", "path": "C:/code/acme-shop", "remotes": {"origin": "git@github.com:acme/shop.git"},
                "branch": "main", "last_commit": "fix", "uncommitted_files": 2}):
            said = at.git_repo_info("shop")
        for part in ("owner acme, repo shop", "Branch main", "2 uncommitted"):
            self.assertIn(part, said)

    def test_from_the_last_look(self):
        with mock.patch.object(devices, "run_on_laptop", return_value={"ok": False, "offline": True, "error": "off"}):
            self.assertIn("from the last scan", at.git_repo_info("acme"))
            self.assertIn("no git remote", at.git_repo_info("notes"))
            self.assertTrue(at.git_repo_info("unknown thing").startswith(at.LAPTOP_DOWN))


if __name__ == "__main__":
    unittest.main()
