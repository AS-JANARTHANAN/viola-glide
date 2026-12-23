"""Talks are kept in records of 24 hours; the first word after that opens a new one."""
import unittest
from unittest import mock

import testkit
from datetime import datetime, timedelta, timezone

import memory

START = datetime(2026, 3, 10, 9, 0, tzinfo=timezone.utc)


class Days(unittest.TestCase):
    def setUp(self):
        for c in testkit.account().collection("conversations").get():
            for i in c.reference.collection("interactions").get():
                i.reference.delete()
            c.reference.delete()

    def test_one_day_is_one_record_across_channels(self):
        a = memory.log_interaction("chat", "open the invoice", at=START)
        b = memory.log_interaction("task", "sent the invoice", at=START + timedelta(hours=23))
        self.assertEqual(a, b)
        doc = memory.conversation_list()[0]
        self.assertEqual((doc["count"], sorted(doc["channels"])), (2, ["chat", "task"]))
        self.assertIn("invoice", doc["keywords"])

    def test_after_24_hours_a_new_one(self):
        a = memory.log_interaction("chat", "one", at=START)
        b = memory.log_interaction("chat", "two", at=START + timedelta(hours=25))
        self.assertNotEqual(a, b)

    def test_the_same_key_replaces_and_keeps_its_time(self):
        memory.log_interaction("call_in", "half a call", at=START, key="room")
        cid = memory.log_interaction("call_in", "the whole call", at=START + timedelta(minutes=5), key="room")
        kept = testkit.account().collection("conversations").document(cid).collection("interactions").get()
        self.assertEqual(len(kept), 1)
        self.assertEqual((kept[0].to_dict()["text"], kept[0].to_dict()["at"]), ("the whole call", START))
        self.assertEqual(memory.conversation_list()[0]["count"], 1)

    def test_a_broken_store_never_breaks_the_talk(self):
        with mock.patch.object(memory, "_current", side_effect=RuntimeError("disk")), mock.patch("builtins.print"):
            self.assertEqual(memory.log_interaction("chat", "hello"), "")

    def test_recent_context_is_oldest_first_and_only_from_today(self):
        now = datetime.now(timezone.utc)
        memory.log_interaction("chat", "first thing", at=now - timedelta(hours=2))
        memory.log_interaction("task", "second thing", actions=[{"tool": "open", "args": "deck", "result": "opened"}], at=now)
        said = memory.recent_context()
        self.assertLess(said.index("first thing"), said.index("second thing"))
        self.assertIn("open(deck) -> opened", said)

    def test_old_talk_is_not_recent(self):
        memory.log_interaction("chat", "long ago", at=START)
        self.assertEqual(memory.recent_context(), "Nothing yet in the last 24 hours.")


if __name__ == "__main__":
    unittest.main()
