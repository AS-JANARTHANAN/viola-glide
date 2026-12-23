""""No, the other one" said during a task corrects it; anything new waits its turn."""
import unittest
from unittest import mock

import testkit
import screen_agent as sa


class Course(unittest.TestCase):
    def test_corrections(self):
        for said in ("no, the blue one", "wait, not that", "actually make it red", "illa, adutha one", "I mean the left one"):
            self.assertTrue(sa.CORRECTS.search(said), said)
        for said in ("open Chrome", "now add a title", "note this down", "north side"):
            self.assertFalse(sa.CORRECTS.search(said), said)

    def test_a_correction_goes_into_the_running_task(self):
        for q in ("no, the blue one", "add a title after that"):
            sa._live_q.put(sa.Job(rank=(1, next(sa._counter)), goal=q, device="laptop"))
        live, past = mock.Mock(), []
        with mock.patch.object(sa, "_tell"):
            goal, changed = sa._meanwhile(mock.Mock(), live, past, "pick a shirt")
        self.assertTrue(changed)
        self.assertIn("the blue one", goal)
        self.assertNotIn("title", goal)
        self.assertEqual((live.waiting, sa._live_q.get_nowait().goal), (1, "add a title after that"))


if __name__ == "__main__":
    unittest.main()
