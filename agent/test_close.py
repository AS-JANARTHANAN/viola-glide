"""'Close everything except ...': what is said, what stays, and that a misheard name closes nothing. No window is touched."""
import unittest
from unittest import mock

import laptop_screen as ls
import screen_plan as sp

WINDOWS = {1: ("chrome.exe", "Claude tips - Google Chrome"), 2: ("claude.exe", "Claude"), 3: ("whatsapp.root.exe", "WhatsApp"), 4: ("applicationframehost.exe", "Settings"),
           5: ("resolve.exe", "DaVinci Resolve - demo"), 6: ("windowsterminal.exe", "build")}


class Close(unittest.TestCase):
    def pick(self, keep):
        with mock.patch.object(ls, "window_info", WINDOWS.get):
            return ls.to_close(keep, list(WINDOWS))

    def test_what_is_said(self):
        for said, keep in (("close everything except Chrome, Glide and Claude", "Chrome, Glide and Claude"), ("Close all the other apps except chrome", "chrome"),
                           ("close all apps but chrome so the laptop is fast", "chrome"), ("chrome thavira ellam close pannu", "chrome"),
                           ("deii chrome glide  claude thavira micham elathaium close paniruu apo thaan laptop speed ahh work agum", "chrome glide claude"),
                           ("குரோம் கிளாட் தவிர மிச்சம் எல்லாத்தையும் க்ளோஸ் பண்ணு", "chrome claude")):
            self.assertEqual(sp.instant(said), [{"action": "window", "do": "close_others", "keep": keep}], said)
        for said in ("close this", "close all tabs except mail", "close the menu", "everything except the title should be bold"):
            self.assertEqual(sp.keep_open(said), "", said)

    def test_the_named_ones_stay(self):
        for keep in ("chrome glide claude", "Chrome, Glide and Claude", "the chrome app and claude"):
            self.assertEqual(self.pick(keep), ([3, 4, 5], [6], ""), keep)

    def test_a_page_about_claude_does_not_keep_the_browser(self):
        self.assertEqual(self.pick("claude")[0], [1, 3, 4, 5])

    def test_an_unknown_name_closes_nothing(self):
        self.assertEqual(self.pick("crome, claude"), ([], [], "crome"))


if __name__ == "__main__":
    unittest.main()
