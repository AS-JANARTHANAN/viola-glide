"""The build stops at a personal name. The repository's own public address is the one exception, and only where it belongs."""
import sys
import unittest
from pathlib import Path

import testkit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "tools"))
import stage


class Names(unittest.TestCase):
    def stopped(self, name, text):
        folder = testkit.DATA / "staged"
        for old in folder.rglob("*.py"):
            old.unlink()
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return stage.not_for_others(folder, ["somebody"])

    def test_the_address_in_its_own_file(self):
        self.assertEqual(self.stopped("agent/updates.py", 'REPO = "Somebody/viola-glide"  # public'), "")

    def test_the_name_anywhere_else(self):
        self.assertTrue(self.stopped("agent/updates.py", 'REPO = "Somebody/viola-glide"\nBY = "somebody"'))
        self.assertTrue(self.stopped("agent/other.py", 'REPO = "Somebody/viola-glide"'))
        self.assertTrue(self.stopped("agent/updates.py", 'PAGE = "Somebody/viola-glide"'))

    def test_a_key(self):
        self.assertTrue(self.stopped("agent/updates.py", "x = '" + "gs" + "k_" + "a1B2" * 10 + "'"))


if __name__ == "__main__":
    unittest.main()
