""""Open Chrome", "YouTube open pannu", "search cats on Google": opened at once; anything longer is thought about."""
import unittest
from unittest import mock

import testkit
import installed_apps
import screen_plan as sp


@mock.patch.object(installed_apps, "find", lambda name: ("Blender", "blender.exe") if name == "blender" else None)
class Open(unittest.TestCase):
    def one(self, said):
        got = sp.instant(said)
        return got[0] if got else None

    def test_programs(self):
        for said, app in (("open chrome", "chrome"), ("Open Google Chrome please", "chrome"), ("chrome open pannu", "chrome"), ("க்ரோம் ஓபன் பண்ணு", "chrome"), ("launch the calculator", "calculator"), ("open blender", "Blender")):
            self.assertEqual(self.one(said), {"action": "open_app", "app": app}, said)

    def test_sites(self):
        self.assertEqual(self.one("open youtube")["url"], "https://www.youtube.com")
        self.assertEqual(self.one("gmail open pannu")["url"], "https://mail.google.com")

    def test_searches(self):
        self.assertEqual(self.one("search red shoes on google")["url"], "https://www.google.com/search?q=red+shoes")
        self.assertEqual(self.one("youtube la lofi & rain search pannu")["url"], "https://www.youtube.com/results?search_query=lofi+%26+rain")

    def test_windows(self):
        self.assertEqual(self.one("minimize this window"), {"action": "window", "do": "minimize", "app": ""})
        self.assertEqual(self.one("switch to chrome"), {"action": "window", "do": "front", "app": "chrome"})
        self.assertEqual(self.one("show desktop"), {"action": "window", "do": "show_desktop"})

    def test_thought_about(self):
        for said in ("open chrome and find my mails", "open the thing", "search cats on google and open the first", "open it", "switch to it"):
            self.assertIsNone(self.one(said), said)


if __name__ == "__main__":
    unittest.main()
