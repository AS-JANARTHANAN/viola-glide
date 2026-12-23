"""A check with the fingerprint holds for ten minutes, for private apps only."""
import unittest
from unittest import mock

import testkit
import wa_tools as wa


class Verified(unittest.TestCase):
    def setUp(self):
        testkit.wipe("config")
        self.clock = testkit.Clock()
        patch = mock.patch.object(wa, "time", self.clock)
        patch.start()
        self.addCleanup(patch.stop)

    def test_ten_minutes(self):
        self.assertFalse(wa.verified())
        wa.mark_verified()
        self.clock.at += 599
        self.assertTrue(wa.verified())
        self.clock.at += 2
        self.assertFalse(wa.verified())

    def test_asked_once_then_open(self):
        with mock.patch.object(wa, "verify_fingerprint", return_value=(True, "ok")) as ask, mock.patch.object(wa, "_phone_command", return_value="Opened"):
            wa.open_phone_app("WhatsApp")
            wa.open_phone_app("Instagram")
            wa.open_phone_app("YouTube")
        self.assertEqual(ask.call_count, 1)

    def test_refused_stays_closed(self):
        with mock.patch.object(wa, "verify_fingerprint", return_value=(False, "Not verified.")), mock.patch.object(wa, "_phone_command") as sent:
            self.assertIn("Not opened", wa.open_phone_app("WhatsApp"))
            self.assertIn("Not opened", wa.open_on_phone("https://wa.me/123"))
        sent.assert_not_called()


if __name__ == "__main__":
    unittest.main()
