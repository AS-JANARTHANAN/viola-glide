"""Is a message a question, a failure, something the user asked to be told, or only "done"?"""
import unittest

import testkit
import screen_agent as sa


class News(unittest.TestCase):
    def kind(self, text, goal="open chrome", kind="done"):
        return sa._why_tell(sa.Job(rank=(1, 1), goal=goal), text, kind)

    def test_kinds(self):
        self.assertEqual(self.kind("Place it?", kind="order_check"), "question")
        self.assertEqual(self.kind("Couldn't open it"), "failure")
        self.assertEqual(self.kind('Laptop screen task "x": the screen task failed: no'), "failure")
        self.assertEqual(self.kind("It is open", goal="tell me when it is open"), "asked")
        self.assertEqual(self.kind("It is open"), "done")

    def test_a_failure_goes_before_a_wish(self):
        self.assertEqual(self.kind("Couldn't open it", goal="let me know"), "failure")


if __name__ == "__main__":
    unittest.main()
