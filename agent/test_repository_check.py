"""Before publishing: no dead links between the documents, and no path with somebody's name in it."""
import unittest

import testkit
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "tools"))
import release_check as rc


class Repository(unittest.TestCase):
    def setUp(self):
        self.root = testkit.DATA / "repo"
        (self.root / "docs").mkdir(parents=True, exist_ok=True)

    def put(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")
        return rc.repo(self.root)

    def test_links(self):
        self.put("docs/use.md", "[back](../README.md) [web](https://example.com) [here](#part)")
        self.assertEqual(self.put("README.md", "[use](docs/use.md) ![x](docs/no.png)"), ["README.md: the link to docs/no.png leads nowhere"])
        self.assertEqual(self.put("README.md", "[use](docs/use.md)"), [])

    def test_names(self):
        home = "C:" + "\\Users\\"
        self.assertEqual(self.put("a.py", f"open(r'{home}someone\\x')"), ["a.py: a path with somebody's name in it (C:\\Users\\...)"])
        self.assertEqual(self.put("a.py", f"open(r'{home}YOU\\x')"), [])

    def test_what_a_build_leaves_is_not_looked_at(self):
        (self.root / "target").mkdir(exist_ok=True)
        self.assertEqual(self.put("target/out.md", "[x](nowhere.md)"), [])


if __name__ == "__main__":
    unittest.main()
