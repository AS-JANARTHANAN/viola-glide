"""Messages that came in as notifications: newest last, one chat on request, without WhatsApp's own notices."""
import unittest

import testkit
from datetime import datetime, timedelta, timezone

import wa_tools as wa


class Seen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        now = datetime.now(timezone.utc)
        for i, m in enumerate(({"chat": "Asha", "sender": "Asha", "text": "first"}, {"chat": "Family", "sender": "Ravi", "group": True, "text": "second"},
                               {"chat": "WhatsApp", "sender": "WhatsApp", "text": "Checking for new messages"}, {"chat": "Asha", "sender": "Asha", "text": "third"})):
            testkit.account().collection("whatsapp").add({**m, "at": now + timedelta(minutes=i)})

    def test_newest_last(self):
        said = wa.read_whatsapp(True)
        self.assertLess(said.index("first"), said.index("third"))
        self.assertIn("Ravi in Family: second", said)
        self.assertNotIn("Checking", said)

    def test_one_chat_and_a_limit(self):
        self.assertNotIn("second", wa.read_whatsapp(True, chat="asha"))
        self.assertEqual(wa.read_whatsapp(True, limit=1).count("\n"), 0)
        self.assertIn("No recent WhatsApp notifications from Zed", wa.read_whatsapp(True, chat="Zed"))

    def test_names_of_chats_once(self):
        self.assertEqual(wa.whatsapp_chats(), ["Asha", "Family"])


if __name__ == "__main__":
    unittest.main()
