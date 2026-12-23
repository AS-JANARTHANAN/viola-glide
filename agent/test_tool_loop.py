"""The loop of model and tools: runs what is asked, moves to the next model at a limit, and stops."""
import unittest
from unittest import mock

import testkit
import oai_tools


def call(name, args="{}", cid="1"):
    return {"content": "", "tool_calls": [{"id": cid, "function": {"name": name, "arguments": args}}]}


def add(a, b=1):
    return a + b


class Loop(unittest.TestCase):
    def run_with(self, *answers, models="m1", **kw):
        with mock.patch.object(oai_tools, "chat", side_effect=list(answers)) as self.chat, mock.patch.object(oai_tools.time, "sleep") as self.sleep:
            return oai_tools.run_with_tools("groq", models, [{"role": "user", "content": "x"}], [add], None, **kw)

    def test_a_tool_then_the_answer(self):
        text, done = self.run_with(call("add", '{"a": 2}'), {"content": " It is 3. "})
        self.assertEqual((text, done), ("It is 3.", [{"tool": "add", "args": {"a": 2}, "result": "3"}]))
        self.assertEqual(self.chat.call_args[0][2][-1], {"role": "tool", "tool_call_id": "1", "content": "3"})

    def test_mistakes_go_back_to_the_model(self):
        _, done = self.run_with(call("nothing"), call("add", "{broken"), call("add", '{"z": 1}'), {"content": "sorry"})
        self.assertIn("no tool named nothing", done[0]["result"])
        self.assertTrue(done[1]["result"].startswith("Error") and done[2]["result"].startswith("Error"))

    def test_the_next_model_at_a_limit(self):
        text, _ = self.run_with(oai_tools.APIError("429 rate_limit"), {"content": "hi"}, models=["m1", "m2"])
        self.assertEqual([c[0][1] for c in self.chat.call_args_list], ["m1", "m2"])
        self.assertEqual(text, "hi")

    def test_a_short_wait_when_all_are_at_the_limit(self):
        text, _ = self.run_with(oai_tools.APIError("429 try again in 1.5s"), {"content": "hi"})
        self.sleep.assert_called_once()
        self.assertEqual(text, "hi")

    def test_other_errors_are_not_hidden(self):
        with self.assertRaises(oai_tools.APIError):
            self.run_with(oai_tools.APIError("401 bad key"), models=["m1", "m2"])
        self.assertEqual(self.chat.call_count, 1)

    def test_it_does_not_go_on_forever(self):
        self.assertEqual(self.run_with(*[call("add", '{"a": 1}')] * 3, max_rounds=3)[0], "")


if __name__ == "__main__":
    unittest.main()
