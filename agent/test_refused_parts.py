"""A setting the model doesn't take is dropped and the question asked again; a gone model is replaced once."""
import unittest
from unittest import mock

import testkit
import httpx

import brains
import oai_tools

GOOD = httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})


class Refused(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(oai_tools, "key", lambda p: "k"), mock.patch.object(brains, "tiers", lambda: {"openai": "paid"}),
                  mock.patch.dict(brains._drop, clear=True), mock.patch.dict(brains._instead, clear=True), mock.patch.dict(brains._cool, clear=True), mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, *answers):
        self.sent, todo = [], iter(answers)
        with mock.patch.object(brains, "client", lambda: mock.Mock(post=lambda url, headers, json, timeout: self.sent.append(json) or next(todo))):
            return brains.ask("openai:m", "s", "u")

    def test_dropped_and_remembered(self):
        self.assertEqual(self.ask(httpx.Response(400, text="Unknown parameter: 'reasoning_effort'"), GOOD), "hi")
        self.assertIn("reasoning_effort", self.sent[0])
        self.assertNotIn("reasoning_effort", self.sent[1])
        self.ask(GOOD)
        self.assertNotIn("reasoning_effort", self.sent[0])

    def test_a_gone_model_is_replaced(self):
        with mock.patch.object(brains, "models_of", lambda p: ["gpt-image-9", "gpt-9-luna", "gpt-9-terra"]):
            self.assertEqual(self.ask(httpx.Response(404, text="model not found"), GOOD), "hi")
        self.assertEqual(self.sent[1]["model"], "gpt-9-luna")

    def test_an_error_that_is_not_about_a_setting(self):
        with self.assertRaisesRegex(brains.Refused, "^401 bad key"):
            self.ask(httpx.Response(401, text="bad key"))
        self.assertGreater(brains.wait_for("openai:m"), 500)

    def test_it_gives_up(self):
        with self.assertRaises(brains.Refused):
            self.ask(*[httpx.Response(400, text=f"bad {w}") for w in ("reasoning_effort", "service_tier", "max_completion_tokens", "response_format")], httpx.Response(400, text="bad anything"))

    def test_nested_settings(self):
        body = {"generationConfig": {"thinkingConfig": {}, "maxOutputTokens": 1}}
        self.assertEqual(brains._fits("thinking level is not supported", body, set()), "thinkingConfig")
        self.assertEqual(brains._without(body, {"thinkingConfig"}), {"generationConfig": {"maxOutputTokens": 1}})
        self.assertIsNone(brains._fits("thinking level is not supported", body, {"thinkingConfig"}))


if __name__ == "__main__":
    unittest.main()
