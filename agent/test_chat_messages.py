"""A talk in Gemini's form turned into the form the other providers read."""
import unittest

import testkit
from types import SimpleNamespace as N

import oai_tools


def part(text=None, mime=None):
    return N(text=text, inline_data=N(mime_type=mime) if mime else None)


class Messages(unittest.TestCase):
    TALK = [N(role="user", parts=[part("Hello"), part(" there")]), N(role="model", parts=[part("Hi")]), N(role="user", parts=None),
            N(role="user", parts=[part(mime="audio/wav")])]

    def test_roles_and_words(self):
        self.assertEqual(oai_tools.messages_from_contents("be kind", self.TALK), [
            {"role": "system", "content": "be kind"}, {"role": "user", "content": "Hello there"}, {"role": "assistant", "content": "Hi"},
            {"role": "user", "content": "(voice note)"}])

    def test_only_the_last_message_decides_about_pictures(self):
        self.assertTrue(oai_tools.has_audio(self.TALK))
        self.assertFalse(oai_tools.has_visual(self.TALK))
        self.assertTrue(oai_tools.has_visual([N(role="user", parts=[part(mime="image/jpeg")])]))
        self.assertFalse(oai_tools.has_audio([*self.TALK, N(role="user", parts=[part("ok")])]))


if __name__ == "__main__":
    unittest.main()
