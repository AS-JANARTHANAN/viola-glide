"""Which windows Glide may read: never a password or bank page, a terminal only after a yes, and that yes runs out."""
import unittest

import testkit
import laptop_screen as ls


class Windows(unittest.TestCase):
    def setUp(self):
        ls.UNLOCKED.clear()

    tearDown = setUp

    def test_private_ones(self):
        for exe, title in (("keepass.exe", "Database"), ("chrome.exe", "Sign in - Shop"), ("chrome.exe", "My Bank"), ("chrome.exe", "Log in"), ("chrome.exe", "Signing in to your account"), ("chrome.exe", "Signing you in..."), ("chrome.exe", "weblogin"), ("msedge.exe", "New InPrivate tab"), ("consent.exe", "")):
            self.assertIn("HIDDEN", ls.verdict(exe, title), title)
        for exe, title in (("chrome.exe", "Riverbank walks"), ("winword.exe", "Signing the lease"), ("chrome.exe", "Our blog in Tamil"), ("notepad.exe", "list.txt"), ("resolve.exe", "Project")):
            self.assertEqual(ls.verdict(exe, title), "", title)

    def test_locked_until_a_yes(self):
        self.assertIn("off-limits", ls.verdict("cmd.exe", "x"))
        ls.UNLOCKED.update(ls.unlock_names("command prompt"))
        ls.UNLOCK_USED[0] = ls.time.time()
        self.assertEqual(ls.verdict("cmd.exe", "x"), "")
        self.assertNotEqual(ls.verdict("cmd.exe", "password"), "")
        self.assertIn("off-limits", ls.verdict("regedit.exe", "x"))

    def test_it_locks_again(self):
        ls.UNLOCKED.add("cmd.exe")
        ls.UNLOCK_USED[0] = ls.time.time() - ls.UNLOCK_SECONDS - 1
        self.assertIn("off-limits", ls.verdict("cmd.exe", "x"))

    def test_names_of_what_can_be_unlocked(self):
        for said, exe in (("VS Code", "code.exe"), ("Claude", "claude.exe"), ("regedit.exe", "regedit.exe"), ("Task Manager", "taskmgr.exe")):
            self.assertIn(exe, ls.unlock_names(said), said)
        self.assertEqual(ls.unlock_names("keepass"), set())
        self.assertEqual(ls.unlock_names("everything"), set(ls.OFF_LIMITS))


if __name__ == "__main__":
    unittest.main()
