"""Which refusals are shown to the user as a rule, and which only mean "look again"."""
import unittest

import testkit
import laptop_screen as ls


class Refusals(unittest.TestCase):
    def test_rules(self):
        self.assertIn("payments are never done", ls.rule_refusal("Refused: 'UPI' is a payment option (never)."))
        self.assertIn("private", ls.rule_refusal("Refused: this window is private."))
        self.assertEqual(ls.rule_refusal("Refused: Viola never types this command, because it wipes a drive."), "Viola never types this command, because it wipes a drive.")

    def test_not_a_rule(self):
        for err in (None, "", "Refused: look again, the button moved.", "CHANGED NOTHING", "payment option (never)"):
            self.assertIsNone(ls.rule_refusal(err), err)


if __name__ == "__main__":
    unittest.main()
