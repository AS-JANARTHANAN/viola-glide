"""Which program runs in a terminal window, and is it busy, waiting or idle?"""
import unittest

import testkit
import screen_eye as eye


class Terminals(unittest.TestCase):
    def test_which_program(self):
        for title, text, want in (("work", "? for shortcuts", "Claude Code"), ("x", "OpenAI Codex", "Codex"), ("x", "Gemini CLI", "Gemini"), ("x", "PS C:\\work> dir", "PowerShell"),
                                  ("x", "C:\\work>dir", "Command Prompt"), ("x", "me@pc:~/work$ ls", "Linux"), ("x", "hello", "a terminal")):
            self.assertIn(want, eye.terminal_kind(title, text), text)

    def test_what_it_is_doing(self):
        for text, want in (("Reading files (esc to interrupt)", "working now"), ("Do you want to go on? (y/n)", "waiting for his answer"), ("PS C:\\work>", "idle at its prompt"),
                           ("some output", "")):
            self.assertEqual(eye.terminal_state("", text), want, text)

    def test_only_the_last_lines_count(self):
        self.assertEqual(eye.terminal_state("", "esc to interrupt\n" + "line\n" * 20 + "PS C:\\work>"), "idle at its prompt")

    def test_a_key_on_the_screen_is_hidden(self):
        made_up = "sk-" + "a1B2" * 6
        self.assertNotIn(made_up, eye.redact(f"export X_API_KEY={made_up}"))


if __name__ == "__main__":
    unittest.main()
