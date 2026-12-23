""""Take over" said twice, or the same task sent again, starts nothing new; a repeated live command does."""
import unittest

import testkit
import screen_agent as sa


def job(goal, acts=()):
    return sa.Job(rank=(1, next(sa._counter)), goal=goal, acts=list(acts))


class Twice(unittest.TestCase):
    def setUp(self):
        sa._now["phone"] = None
        self.addCleanup(sa._now.__setitem__, "phone", None)

    def test_while_it_runs(self):
        sa._now["phone"] = job("Search shoes!")
        self.assertIn("Already doing that", sa._duplicate(job("search shoes")))
        self.assertIn("Already on the phone screen", sa._duplicate(job("")))
        self.assertEqual(sa._duplicate(job("search shirts")), "")

    def test_a_finished_one_may_come_again(self):
        sa._now["phone"] = done = job("search shoes")
        done.result = "Found three."
        self.assertEqual(sa._duplicate(job("search shoes")), "")

    def test_next_twice_means_twice(self):
        sa._now["phone"] = job("next")
        self.assertEqual(sa._duplicate(job("next", [{"action": "tap", "n": 1}])), "")

    def test_waiting_in_the_queue(self):
        sa._qs["phone"].put(job("order milk"))
        self.addCleanup(sa._qs["phone"].get_nowait)
        self.assertIn("already queued", sa._duplicate(job("Order milk")))


if __name__ == "__main__":
    unittest.main()
