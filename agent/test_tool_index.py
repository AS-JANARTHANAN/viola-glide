"""The one-line list of tools a small model picks from, and what is done with its choice."""
import unittest
from unittest import mock

import testkit
import json

import oai_tools


def tool(name, text=""):
    return {"type": "function", "function": {"name": name, "description": text}}


TOOLS = [tool("open_page", "Open a page. Use it for links.\nArgs: url"), tool("find_files", "Find files"), tool("say", "")]


class Index(unittest.TestCase):
    def test_first_sentence_only(self):
        self.assertEqual(oai_tools.tool_index(TOOLS), "- open_page: Open a page\n- find_files: Find files\n- say: ")

    def pick(self, answer):
        with mock.patch.object(oai_tools, "chat", return_value={"content": answer}) as self.sent:
            return [t["function"]["name"] for t in oai_tools.shortlist("groq", "gpt-oss-20b", [
                {"role": "system", "content": "s"}, {"role": "user", "content": "find it"}], TOOLS, n=2)]

    def test_the_choice(self):
        self.assertEqual(self.pick(json.dumps({"tools": ["find_files", "find_files", "invented", "say", "open_page"]})), ["find_files", "say"])
        self.assertEqual(self.sent.call_args[1]["reasoning_effort"], "low")
        self.assertNotIn("system: s", self.sent.call_args[0][2][1]["content"])

    def test_no_choice(self):
        for answer in ("not json", "", '{"tools": null}', None):
            self.assertEqual(self.pick(answer), [], answer)

    def test_a_rejected_call_names_the_missing_tool(self):
        err = "400 attempted to call tool 'find_files' which was not in request.tools"
        self.assertEqual(oai_tools._wanted_tool(err, TOOLS, [TOOLS[0]])["function"]["name"], "find_files")
        self.assertIsNone(oai_tools._wanted_tool(err, TOOLS, TOOLS))
        self.assertIsNone(oai_tools._wanted_tool("400 attempted to call tool 'rob' which", TOOLS, []))


if __name__ == "__main__":
    unittest.main()
