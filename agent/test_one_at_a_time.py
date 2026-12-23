"""Two programs never work on the screen together, and a program that ends lets go at once."""
import unittest

import testkit
import os
import subprocess
import sys
from unittest import mock

import acting

OTHER = "import testkit, acting, sys\nf = acting.take()\nprint('has it', flush=True)\nsys.stdin.read()"


class One(unittest.TestCase):
    def other(self):
        env = {**os.environ, "VIOLA_TAG": "ViolaTest"}
        p = subprocess.Popen([sys.executable, "-c", OTHER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd=os.path.dirname(os.path.abspath(acting.__file__)))
        self.addCleanup(p.stdout.close)
        self.assertEqual(p.stdout.readline().strip(), "has it")
        return p

    def test_the_other_one_works(self):
        p = self.other()
        with self.assertRaises(acting.Busy):
            acting.take()
        p.stdin.close()
        p.wait(10)
        acting.take().close()

    def test_a_crash_lets_go(self):
        p = self.other()
        p.kill()
        p.wait(10)
        p.stdin.close()
        acting.take().close()

    def test_a_new_task_while_the_last_one_ends(self):
        first = acting.take()
        second = acting.take()  # "stop", and at once the next command
        first.close()
        first.close()
        self.assertTrue(self.is_kept(), "the second still works")
        second.close()
        self.assertFalse(self.is_kept())

    def is_kept(self) -> bool:
        """What another program finds."""
        env = {**os.environ, "VIOLA_TAG": "ViolaTest"}
        out = subprocess.run([sys.executable, "-c", OTHER.replace("sys.stdin.read()", "")], capture_output=True, text=True, env=env, cwd=os.path.dirname(os.path.abspath(acting.__file__)))
        return "Busy" in out.stderr and "has it" not in out.stdout

    def test_a_start_that_fails_keeps_nothing(self):
        import laptop_screen as ls

        with mock.patch.object(ls.Session, "_begin", side_effect=ValueError("no bar")), self.assertRaises(ValueError):
            ls.Session("x")
        self.assertFalse(self.is_kept())


if __name__ == "__main__":
    unittest.main()
