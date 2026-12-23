"""One question to a provider: a garbled tool call is asked again, a real error is told in its own words."""
import unittest
from unittest import mock

import testkit
import httpx

import oai_tools


class Errors(unittest.TestCase):
    def ask(self, *answers, **kw):
        todo = iter(answers)
        with mock.patch.object(httpx, "post", side_effect=lambda *a, **k: next(todo)) as self.post:
            return oai_tools.chat("groq", "m", [], **{"tools": None, **kw})

    GOOD = httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    def test_garbled_once(self):
        self.assertEqual(self.ask(httpx.Response(400, text="tool_use_failed"), self.GOOD)["content"], "hi")

    def test_a_tool_that_was_not_offered_is_added(self):
        tool = {"type": "function", "function": {"name": "find_files"}}
        self.ask(httpx.Response(400, text="attempted to call tool 'find_files' which was not in request.tools"), self.GOOD, catalog=[tool])
        self.assertEqual(self.post.call_args[1]["json"]["tools"], [tool])

    def test_the_error_is_told(self):
        with self.assertRaisesRegex(oai_tools.APIError, "^429 slow down"):
            self.ask(httpx.Response(429, text="slow down"))
        with self.assertRaisesRegex(oai_tools.APIError, "tool_use_failed"):
            self.ask(*[httpx.Response(400, text="tool_use_failed")] * 3)
        self.assertEqual(self.post.call_count, 3)


if __name__ == "__main__":
    unittest.main()
