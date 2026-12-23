"""Buttons that need a yes, warnings that can't be undone, and boxes that hold something secret."""
import unittest

import testkit
import laptop_screen as ls


class Buttons(unittest.TestCase):
    def test_need_a_yes(self):
        for label in ("Send", "Delete", "Place your order", "Uninstall", "Log out", "Pay \u20b9500", "Publish"):
            self.assertTrue(ls.RISKY.search(label), label)
        for label in ("Play", "Sender list", "Next", "Zoom in", "Payload"):
            self.assertFalse(ls.RISKY.search(label), label)

    def test_never_paid(self):
        for label in ("UPI", "Credit card", "Net Banking", "Pay now"):
            self.assertTrue(ls.PAYMENT.search(label), label)
        self.assertFalse(ls.PAYMENT.search("Cash on Delivery"))
        self.assertTrue(ls.COD.search("Cash on Delivery"))

    def test_no_way_back(self):
        for text in ("This can\u2019t be undone", "It will be deleted permanently", "This cannot be reversed"):
            self.assertTrue(ls.FINAL.search(text), text)
        for label in ("Cancel", "Keep project", "Don't delete", "Not now"):
            self.assertTrue(ls.WAY_OUT.fullmatch(label), label)
        self.assertFalse(ls.WAY_OUT.fullmatch("Delete"))

    def test_beside_the_warning_only(self):
        r = ls.Reader.__new__(ls.Reader)
        r.final = [(400, 300, 700, 320)]
        self.assertTrue(r._is_final("OK", (600, 400, 660, 430)))
        self.assertFalse(r._is_final("Cancel", (500, 400, 560, 430)))
        self.assertFalse(r._is_final("OK", (600, 900, 660, 930)))
        self.assertFalse(r._is_final("OK", None))

    def test_secret_boxes(self):
        for name in ("Password", "Enter OTP", "Card number", "CVV"):
            self.assertTrue(ls.SECRET_FIELD.search(name), name)
        self.assertFalse(ls.SECRET_FIELD.search("Spinach recipe"))


if __name__ == "__main__":
    unittest.main()
