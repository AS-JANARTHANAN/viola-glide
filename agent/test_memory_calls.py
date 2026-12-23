"""A call written down as a chat: one message per line, with the time it was said."""
import unittest

import testkit
from datetime import datetime, timezone

import memory

STARTED = datetime(2026, 3, 10, 9, 0, tzinfo=timezone.utc)


class Calls(unittest.TestCase):
    def setUp(self):
        testkit.wipe("messages", "chats")

    def test_lines(self):
        memory.save_call_chat("room1", "incoming", "", "[14:30:05] the user: Hi\nnoise\n[14:30:09] Viola: Good afternoon", STARTED)
        msgs = sorted((m.to_dict() for m in testkit.account().collection("messages").get()), key=lambda m: m["at"])
        self.assertEqual([(m["from"], m["text"]) for m in msgs], [("sir", "Hi"), ("viola", "Good afternoon")])
        self.assertEqual((msgs[1]["at"] - msgs[0]["at"]).seconds, 4)
        self.assertEqual(testkit.account().collection("chats").document("room1").get().get("kind"), "call")

    def test_nothing_said_or_already_written(self):
        memory.save_call_chat("room2", "incoming", "", "noise only", STARTED)
        memory.save_call_chat("room3", "incoming", "", "[14:30:05] the user: Hi", STARTED, live=True)
        self.assertEqual(testkit.account().collection("chats").get(), [])

    def test_a_live_line_names_the_talk_after_its_first_words(self):
        memory.live_line("room4", "sir", "open the big invoice from last week for me please")
        memory.live_line("room4", "sir", "and now close it")
        chat = testkit.account().collection("chats").document("room4").get().to_dict()
        self.assertEqual(chat["title"], "open the big invoice from last week")
        self.assertEqual(chat["last"], "and now close it")


if __name__ == "__main__":
    unittest.main()
