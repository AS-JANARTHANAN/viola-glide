"""What is sent to each provider: pictures, short thinking, and the limit on words, in its own format."""
import unittest
from unittest import mock

import testkit
import brains
import oai_tools


@mock.patch.object(oai_tools, "key", lambda p: "k")
@mock.patch.object(brains, "tiers", lambda: {"gemini": "free"})
class Bodies(unittest.TestCase):
    def body(self, provider, model="m", shots=(), as_json=True, smart=False, most=900):
        return brains._body(provider, model, "SYS", "USER", list(shots), as_json, smart, most)

    def test_the_key_is_in_a_header_never_in_the_address(self):
        for provider in ("gemini", "anthropic", "openai", "groq", "openrouter"):
            with mock.patch.object(oai_tools, "key", lambda p: "SECRET-KEY"):
                url, headers, body = self.body(provider)
            self.assertNotIn("SECRET-KEY", url)
            self.assertIn("SECRET-KEY", str(headers))
            self.assertNotIn("SECRET-KEY", str(body))

    def test_gemini(self):
        url, _, body = self.body("gemini", "gemini-3.5-flash-lite", ["PIC"])
        self.assertIn("/gemini-3.5-flash-lite:generateContent", url)
        self.assertEqual(body["contents"][0]["parts"][0]["inlineData"]["data"], "PIC")
        self.assertEqual(body["generationConfig"]["thinkingConfig"]["thinkingLevel"], "minimal")
        self.assertEqual(body["generationConfig"]["mediaResolution"], "MEDIA_RESOLUTION_LOW")
        self.assertNotIn("serviceTier", body)
        self.assertEqual(self.body("gemini", "gemini-3.8-flash")[2]["generationConfig"]["thinkingConfig"]["thinkingLevel"], "low")

    def test_a_paid_gemini_key_goes_first_in_the_queue(self):
        with mock.patch.object(brains, "tiers", lambda: {"gemini": "paid"}):
            self.assertEqual(self.body("gemini")[2]["serviceTier"], "priority")

    def test_anthropic(self):
        _, headers, body = self.body("anthropic", shots=["PIC"])
        self.assertIn("anthropic-version", headers)
        self.assertEqual(body["messages"][0]["content"][0]["source"]["data"], "PIC")
        self.assertEqual(body["thinking"], {"type": "disabled"})
        smart = self.body("anthropic", smart=True)[2]
        self.assertNotIn("thinking", smart)
        self.assertGreater(smart["max_tokens"], body["max_tokens"])

    def test_the_openai_kind(self):
        body = self.body("openai")[2]
        self.assertEqual((body["messages"][1]["content"], body["reasoning_effort"], body["response_format"]), ("USER", "none", {"type": "json_object"}))
        self.assertTrue(self.body("openai", shots=["PIC"])[2]["messages"][1]["content"][0]["image_url"]["url"].endswith("PIC"))
        self.assertNotIn("response_format", self.body("groq", as_json=False)[2])
        self.assertEqual(self.body("groq", "openai/gpt-oss-120b")[2]["reasoning_effort"], "low")
        self.assertNotIn("reasoning_effort", self.body("groq", "qwen/x")[2])

    def test_a_model_on_this_pc_stays_on_this_pc(self):
        self.assertTrue(self.body("ollama")[0].startswith("http://127.0.0.1:11434/"))


if __name__ == "__main__":
    unittest.main()
