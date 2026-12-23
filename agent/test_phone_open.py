""""Open Edits" on the phone: the app by its name, and never a widget that only lists it."""
import unittest

import testkit
import screen_plan as sp

HOME = "com.android.launcher3"
WIDGET = "1 [item] Screen time, Edits 2 h\n2 [button] Edits"


class Open(unittest.TestCase):
    def test_names(self):
        for said, app in (("open Edits", "edits"), ("Edits open pannu", "edits"), ("open the CapCut app on my phone", "capcut"), ("எடிட்ஸ் ஓபன் பண்ணு", "edits")):
            self.assertEqual(sp.open_named(said), {"action": "open_app", "app": app}, said)
        for said in ("open the last project", "open it", "open the first video", "play"):
            self.assertIsNone(sp.open_named(said), said)

    def test_on_the_home_screen_the_app(self):
        self.assertEqual(sp.at_once("open edits", HOME, WIDGET), {"action": "open_app", "app": "edits"})
        self.assertEqual(sp.at_once("open edits", "com.other", WIDGET)["action"], "tap")

    def test_a_model_that_presses_a_widget(self):
        tap = {"action": "tap", "n": 2}
        self.assertEqual(sp.app_on_home(tap, "open edits now", HOME, WIDGET), {"action": "open_app", "app": "Edits"})
        self.assertEqual(sp.app_on_home(tap, "how long was I on the phone", HOME, WIDGET), tap)
        self.assertEqual(sp.app_on_home(tap, "open edits", "com.other", WIDGET), tap)


if __name__ == "__main__":
    unittest.main()
