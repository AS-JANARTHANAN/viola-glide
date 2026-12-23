"""Messages are neither read nor sent without the code, and only sent when the phone says so."""
import unittest
from unittest import mock

import testkit
import wa_tools as wa


class Locked(unittest.TestCase):
    def test_nothing_without_the_code(self):
        self.assertEqual(wa.read_whatsapp(False), wa.LOCKED)
        self.assertEqual(wa.send_whatsapp(False, "Asha", "hi"), wa.LOCKED)
        self.assertEqual(wa.send_sms(False, "Asha", "hi"), wa.LOCKED)
        self.assertEqual(testkit.account().collection("devices").document("phone").collection("wa_outbox").get(), [])

    def send(self, **answer):
        box = testkit.account().collection("devices").document("phone").collection("wa_outbox")
        for d in box.get():
            d.reference.delete()
        with mock.patch.object(wa, "time", testkit.Clock(each=lambda: box.get()[0].reference.update(answer) if answer else None)):
            return wa.send_whatsapp(True, "Asha", "on my way")

    def test_sent_only_when_the_phone_says_so(self):
        self.assertEqual(self.send(state="sent"), "Sent to Asha: on my way")
        self.assertEqual(self.send(state="failed", error="no open chat"), "Couldn't send: no open chat")
        self.assertEqual(self.send(), "Couldn't send: The phone didn't respond.")

    def test_sms_to_a_name(self):
        with mock.patch.object(wa, "resolve_contact", return_value=({"name": "Asha", "number": "90000"}, "")), \
                mock.patch.object(wa, "_replies", return_value=iter([{"state": "done"}])) as sent:
            self.assertEqual(wa.send_sms(True, "asha", "hi"), "SMS sent to Asha (90000): hi")
        self.assertEqual(sent.call_args[0][0]["to"], "90000")

    def test_an_unclear_name_sends_nothing(self):
        with mock.patch.object(wa, "resolve_contact", return_value=(None, "Which Ravi?")), mock.patch.object(wa, "_replies") as sent:
            self.assertEqual(wa.send_sms(True, "ravi", "hi"), "Which Ravi?")
        sent.assert_not_called()


if __name__ == "__main__":
    unittest.main()
