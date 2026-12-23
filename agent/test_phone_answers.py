"""What the phone answers to a request: done, failed, refused, or nothing at all."""
import unittest
from unittest import mock

import testkit
import wa_tools as wa


class Answers(unittest.TestCase):
    def setUp(self):
        for d in testkit.account().collection("devices").document("phone").collection("commands").get():
            d.reference.delete()

    def phone(self, *answers):
        """The phone writes one of these after every wait."""
        todo = list(answers)

        def answer():
            if todo:
                testkit.account().collection("devices").document("phone").collection("commands").get()[0].reference.update(todo.pop(0))
        return mock.patch.object(wa, "time", testkit.Clock(each=answer))

    def test_done_failed_silent(self):
        with self.phone({"state": "running"}, {"state": "done"}):
            self.assertEqual(wa.open_phone_app("YouTube"), "Opened YouTube on the phone.")
        self.setUp()
        with self.phone({"state": "failed", "error": "no such app"}):
            self.assertEqual(wa.open_phone_app("Zzz"), "Couldn't: no such app")
        self.setUp()
        with self.phone():
            self.assertIn("didn't respond", wa.open_phone_app("YouTube"))

    def test_a_fingerprint_counts_only_when_it_says_verified(self):
        for answer, good in (({"state": "done", "verified": True}, True), ({"state": "done"}, False), ({"state": "done", "verified": "yes"}, False),
                             ({"state": "failed", "error": "cancelled"}, False)):
            self.setUp()
            with self.phone(answer):
                self.assertEqual(wa.verify_fingerprint("open")[0], good, answer)

    def test_a_late_fingerprint_is_worth_nothing(self):
        with self.phone():
            self.assertFalse(wa.verify_fingerprint("open", timeout=3)[0])
        kept = testkit.account().collection("devices").document("phone").collection("commands").get()[0]
        self.assertEqual(kept.get("state"), "expired")


if __name__ == "__main__":
    unittest.main()
