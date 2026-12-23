"""How long to wait at a limit: a second or two is waited for, a day is not."""
import unittest

import testkit
import oai_tools


class Waits(unittest.TestCase):
    def test_short_ones(self):
        self.assertAlmostEqual(oai_tools._short_wait("429 Please try again in 607.5ms."), 0.8075)
        self.assertAlmostEqual(oai_tools._short_wait("429 Please try again in 2.1s."), 2.3)

    def test_too_long_or_unknown(self):
        for err in ("429 try again in 12s", "429 tokens per day (TPD), try again in 1s", "429 slow down", ""):
            self.assertIsNone(oai_tools._short_wait(err), err)


if __name__ == "__main__":
    unittest.main()
