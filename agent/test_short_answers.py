"""Yes, no, stop, pause and "that's all": the whole message, never a word inside a longer one."""
import unittest

import testkit
import screen_agent as sa


class Answers(unittest.TestCase):
    def check(self, rx, yes, no):
        for x in yes:
            self.assertTrue(rx.match(x), x)
        for x in no:
            self.assertFalse(rx.match(x), x)

    def test_answers(self):
        self.check(sa._YES, ("yes", "Ok!", "sari", "go ahead", "aama"), ("yes but not that one", "okra recipe", "don't", "yesterday"))
        self.check(sa._NO, ("no", "vendam", "Don't.", "illa"), ("no problem, send it", "note"))
        self.check(sa._STOP, ("stop", "please stop", "podhum"), ("stop the video", "stopwatch"))
        self.check(sa._CLOSE, ("close glide", "that's all", "turn off glide"), ("close the window", "bye bye text to mum"))
        self.check(sa.PAUSE, ("wait", "one minute", "konjam iru"), ("wait for the page to load",))

    def test_always_or_for_this_chat(self):
        self.assertTrue(sa._YES_MORE.match("always allow")[1])
        self.assertTrue(sa._YES_MORE.match("எப்போதும்")[1])
        self.assertIsNone(sa._YES_MORE.match("yes for this chat")[1])
        self.assertIsNone(sa._YES_MORE.match("allow the download"))


if __name__ == "__main__":
    unittest.main()
