"""Where a key comes from: Viola's own file first, and with VIOLA_KEYS=file nothing else."""
import unittest
from unittest import mock

import testkit
import os

import oai_tools


class Keys(unittest.TestCase):
    def setUp(self):
        self.file = testkit.DATA / ".env"
        self.addCleanup(self.file.unlink, missing_ok=True)

    def write(self, text, at):
        self.file.write_text(text, encoding="utf-8")
        os.utime(self.file, (at, at))

    def test_the_file_wins_over_a_forgotten_one_in_windows(self):
        with mock.patch.dict(os.environ, GROQ_API_KEY="from-windows"):
            self.assertEqual(oai_tools.key("groq"), "from-windows")
            self.write("GROQ_API_KEY=from-file\n", 1000)
            self.assertEqual(oai_tools.key("groq"), "from-file")
            self.write("VIOLA_KEYS=file\n", 2000)
            self.assertEqual(oai_tools.key("groq"), "")
            self.assertFalse(oai_tools.available("groq"))

    def test_a_changed_file_is_read_again(self):
        self.write("GROQ_API_KEY=one\n", 3000)
        self.assertEqual(oai_tools.key("groq"), "one")
        self.write("GROQ_API_KEY= two \n", 4000)
        self.assertEqual(oai_tools.key("groq"), "two")

    def test_names(self):
        for spec, parts in (("groq:openai/gpt-oss-120b", ("groq", "openai/gpt-oss-120b")), ("gemini-3.5-flash", ("gemini", "gemini-3.5-flash")),
                            ("ollama:llama3:8b", ("ollama", "llama3:8b")), ("strange:thing", ("gemini", "strange:thing"))):
            self.assertEqual(oai_tools.split(spec), parts)


if __name__ == "__main__":
    unittest.main()
