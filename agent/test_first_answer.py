"""Several models, the first good answer wins: a late or failing one never holds up a step."""
import unittest

import testkit
import threading
import time

import brains


class Race(unittest.TestCase):
    def test_the_first_one_alone_when_it_is_quick(self):
        asked = []
        self.assertEqual(brains.race(["a", "b"], lambda s: asked.append(s) or s, late=5), "a")
        self.assertEqual(asked, ["a"])

    def test_the_next_at_once_when_one_fails(self):
        def call(s):
            if s != "c":
                raise RuntimeError(s)
            return s
        began = time.time()
        self.assertEqual(brains.race(["a", "b", "c"], call, late=30), "c")
        self.assertLess(time.time() - began, 5)

    def test_a_late_one_gets_company_and_its_answer_is_thrown_away(self):
        go, dropped = threading.Event(), []

        def call(s):
            if s == "slow":
                go.wait(10)
            return s
        self.assertEqual(brains.race(["slow", "quick"], call, late=0.05, drop=dropped.append), "quick")
        go.set()
        for _ in range(100):
            if dropped:
                break
            time.sleep(0.02)
        self.assertEqual(dropped, ["slow"])

    def test_the_last_reason_is_told(self):
        def call(s):
            raise RuntimeError(f"{s} is closed")
        with self.assertRaisesRegex(RuntimeError, "b is closed"):
            brains.race(["a", "b"], call, late=5)
        with self.assertRaises(brains.Refused):
            brains.race([], call)


if __name__ == "__main__":
    unittest.main()
