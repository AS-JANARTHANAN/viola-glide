"""A file that a virus scanner took away is named, instead of an error much later."""
import unittest

import testkit
import doctor
import parts


class Parts(unittest.TestCase):
    def setUp(self):
        self.root = testkit.DATA / self._testMethodName
        for name in ("agent/viola_local.py", "python/Lib/json.py", "viola.exe"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("whole", encoding="utf-8")
        self.assertEqual(parts.write(self.root), 3)

    def test_complete(self):
        self.assertEqual(parts.wrong(self.root), [])
        (self.root / "chats.db").write_text("new files are fine", encoding="utf-8")
        self.assertEqual(parts.wrong(self.root), [])

    def test_gone_or_cut_off(self):
        (self.root / "python/Lib/json.py").unlink()
        (self.root / "viola.exe").write_text("wh", encoding="utf-8")
        self.assertEqual(parts.wrong(self.root), ["viola.exe", "python/Lib/json.py"])

    def test_no_list_no_complaint(self):
        self.assertEqual(parts.wrong(self.root / "agent"), [])
        self.assertEqual(parts.wrong(), [], "a checkout has none")

    def test_nothing_outside_the_folder_is_looked_at(self):
        (self.root / parts.LIST).write_text("5 ../secret\nodd line\n\n", encoding="utf-8")
        self.assertEqual(parts.wrong(self.root), [])

    def test_check_yourself_says_it(self):
        said = " ".join(doctor.problems({"keys": True, "engine": True, "gone": ["viola.exe", "a", "b"]}))
        self.assertIn("(viola.exe and 2 more)", said)
        self.assertIn("ViolaSetup.exe", said)


if __name__ == "__main__":
    unittest.main()
