"""How long a model rests, read from the provider's own words."""
import unittest
from unittest import mock

import testkit
import brains


class Pauses(unittest.TestCase):
    def test_every_form(self):
        with mock.patch.dict(brains._cool, clear=True), mock.patch.object(brains, "time", testkit.Clock()):
            for error, seconds in (("429 Please try again in 7.66s", 7.66), ("429 try again in 2m59.56s", 179.56), ("429 try again in 850ms", 0.85),
                                   ('429 "retryDelay": "31s"', 31), ("429 slow down", 30), ("413 too large", 30), ("503 overloaded", 20), ("401 bad key", 600),
                                   ("429 insufficient_quota", 3600), ("429 per day, try again in 3m0s", 180), ("429 subscription_sharing_usage_limit", 900),
                                   ("429 slow down. Upgrade at https://example.com/settings/billing", 30)):
                self.assertAlmostEqual(brains._pause("x", error), seconds, places=2, msg=error)
                self.assertAlmostEqual(brains.wait_for("x"), seconds + 0.2, places=2)

    def test_never_longer_than_six_hours(self):
        with mock.patch.dict(brains._cool, clear=True), mock.patch.object(brains, "time", testkit.Clock()):
            brains._pause("x", "429 try again in 999m0s")
            self.assertLessEqual(brains.wait_for("x"), 6 * 3600 + 1)

    def test_an_unknown_model_does_not_rest(self):
        self.assertEqual(brains.wait_for("never asked"), 0)


if __name__ == "__main__":
    unittest.main()
