"""A plan of several tasks: written down first, then ticked off one by one with a summary at the end."""
import unittest
from unittest import mock

import testkit
import tools


class Plan(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(tools, "PLAN", testkit.DATA / "plan.json")
        patch.start()
        self.addCleanup(patch.stop)

    def test_steps_in_order(self):
        said = tools.make_plan(["open the file", "send it"])
        self.assertIn("1. open the file\n2. send it", said)
        self.assertIn("Next: step 2: send it", tools.finish_step(1, "opened"))

    def test_summary_names_what_failed(self):
        tools.make_plan(["open the file", "send it"])
        tools.finish_step(1, "opened")
        said = tools.finish_step(2, "no internet", done=False)
        self.assertIn("All steps finished", said)
        self.assertIn("send it: failed (no internet)", said)

    def test_a_new_plan_replaces_the_old_one(self):
        tools.make_plan(["old"])
        tools.make_plan(["new"])
        self.assertNotIn("old", tools.finish_step(1, "ok"))

    def test_tamil_steps_survive_the_file(self):
        tools.make_plan(["கோப்பை திற", "அனுப்பு"])
        self.assertIn("அனுப்பு", tools.finish_step(1, "ok"))


if __name__ == "__main__":
    unittest.main()
