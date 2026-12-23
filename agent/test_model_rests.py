"""A model that failed rests for as long as that takes: a minute, minutes, or until tomorrow."""
import unittest
from unittest import mock

import testkit
import models


class Rests(unittest.TestCase):
    def setUp(self):
        self.clock = testkit.Clock()
        for p in (mock.patch.object(models, "time", self.clock), mock.patch.dict(models._COOL, clear=True), mock.patch.dict(models._BUSY, until=0.0)):
            p.start()
            self.addCleanup(p.stop)

    def rest(self, error):
        models._COOL.clear()
        models.failed("m", error)
        return models._COOL.get("m", self.clock.at) - self.clock.at

    def test_how_long(self):
        for error, seconds in (("429 RESOURCE_EXHAUSTED retryDelay: '5s'", 30), ("429 retryDelay: '90s'", 90), ("429", 60),
                               ("429 GenerateRequestsPerDay retryDelay: '3600s'", 3600), ("429 per day", 6 * 3600), ("404 NOT_FOUND", 86400),
                               ("503 UNAVAILABLE", 180), ("read timed out", 120), ("400 bad request", 0)):
            self.assertEqual(self.rest(error), seconds, error)

    def test_the_others_first(self):
        models.failed("a", "503")
        self.assertEqual(models.usable(["a", "b", "b"]), ["b"])
        self.assertFalse(models.ready("a"))
        self.assertIn("a 3m", models.status())
        self.clock.at += 181
        self.assertEqual(models.usable(["a", "b"]), ["a", "b"])
        self.assertEqual(models.status(), "all ready")

    def test_when_all_rest_the_soonest(self):
        models.failed("a", "404")
        models.failed("b", "503")
        self.assertEqual(models.usable(["a", "b"]), ["b"])

    def test_the_next_one_answers(self):
        client = mock.Mock()
        client.models.generate_content.side_effect = [RuntimeError("503"), "bad", "good"]
        self.assertEqual(models.generate(client, "x", chain=["a", "b", "c"], accept=lambda r: r == "good"), ("good", "c"))
        client.models.generate_content.side_effect = RuntimeError("404")
        with self.assertRaisesRegex(RuntimeError, "no model available"):
            models.generate(client, "x", chain=["d"])

    def test_all_of_gemini_is_busy(self):
        self.assertTrue(models.overloaded("503 high demand"))
        self.assertFalse(models.overloaded("429 quota"))
        models.gemini_overloaded(5)
        self.assertTrue(models.gemini_busy())
        self.clock.at += 301
        self.assertFalse(models.gemini_busy())


if __name__ == "__main__":
    unittest.main()
