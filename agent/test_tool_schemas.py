"""A Python function as a tool for a model: names, types and choices arrive unchanged."""
import unittest
from unittest import mock

import testkit
import oai_tools


class Schemas(unittest.TestCase):
    def test_types(self):
        made = oai_tools._schema({"type": "OBJECT", "properties": {"n": {"type": "INTEGER", "minimum": 1, "title": "N"},
                                  "tags": {"type": "ARRAY", "items": {"type": "STRING", "enum": ["a", "b"]}}}, "required": ["n"]})
        self.assertEqual(made, {"type": "object", "properties": {"n": {"type": "integer", "minimum": 1},
                                "tags": {"type": "array", "items": {"type": "string", "enum": ["a", "b"]}}}, "required": ["n"]})

    def test_may_be_empty(self):
        self.assertEqual(oai_tools._schema({"type": "STRING", "nullable": True}), {"type": ["string", "null"]})
        self.assertEqual(oai_tools._schema({"any_of": [{"type": "STRING"}, {"type": "NUMBER"}]}), {"anyOf": [{"type": "string"}, {"type": "number"}]})

    def test_a_tool_without_arguments(self):
        decl = mock.Mock()
        decl.model_dump.return_value = {"name": "list_reminders", "description": "List."}
        self.assertEqual(oai_tools.declaration_to_tool(decl)["function"]["parameters"], {"type": "object", "properties": {}})


if __name__ == "__main__":
    unittest.main()
