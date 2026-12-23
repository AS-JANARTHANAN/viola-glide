"""Work sent to the laptop: done, failed, given up, or interrupted when the laptop goes away."""
import unittest
from unittest import mock

import testkit
from datetime import datetime, timedelta, timezone

import devices


class Jobs(unittest.TestCase):
    def setUp(self):
        testkit.wipe("devices", "jobs")
        self.laptop(datetime.now(timezone.utc))

    def laptop(self, seen):
        testkit.account().collection("devices").document("pc").set({"kind": "laptop", "state": "on", "last_seen": seen})

    def run_with(self, *answers, **kw):
        """Run a job; after each second of waiting the next answer is written into it."""
        todo = list(answers)

        def answer():
            if todo:
                step = todo.pop(0)
                step() if callable(step) else testkit.account().collection("jobs").get()[0].reference.update(step)
        with mock.patch.object(devices, "time", testkit.Clock(each=answer)):
            return devices.run_on_laptop("read_file", {"path": "a.txt"}, **kw)

    def job(self):
        return testkit.account().collection("jobs").get()[0].to_dict()

    def test_done(self):
        self.assertEqual(self.run_with({"state": "running"}, {"state": "done", "result": {"text": "hi"}}), {"ok": True, "text": "hi"})
        self.assertEqual(self.job()["device"], "pc")

    def test_failed(self):
        self.assertEqual(self.run_with({"state": "failed", "error": "no such file"}), {"ok": False, "error": "no such file"})

    def test_a_laptop_that_is_off_gets_no_job(self):
        self.laptop(datetime.now(timezone.utc) - timedelta(hours=1))
        r = devices.run_on_laptop("read_file")
        self.assertTrue(r["offline"])
        self.assertEqual(testkit.account().collection("jobs").get(), [])

    def test_cancelled(self):
        r = self.run_with(cancelled=lambda: True)
        self.assertTrue(r["cancelled"])
        self.assertEqual(self.job()["state"], "cancel")

    def test_silence_in_the_middle(self):
        old = datetime.now(timezone.utc) - timedelta(seconds=devices.JOB_SILENT_AFTER + 5)
        r = self.run_with({"state": "running", "progress_at": old})
        self.assertTrue(r["interrupted"])
        self.assertEqual(self.job()["state"], "interrupted")

    def test_too_long(self):
        r = self.run_with(timeout=5)
        self.assertIn("longer than 5 s", r["error"])
        self.assertEqual(self.job()["state"], "interrupted")

    def test_gone_before_it_started(self):
        r = self.run_with(lambda: self.laptop(datetime.now(timezone.utc) - timedelta(hours=1)), timeout=60)
        self.assertTrue(r["offline"])


if __name__ == "__main__":
    unittest.main()
