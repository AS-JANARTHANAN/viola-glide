"""The rule for final buttons: the same words and the same answers in Python and in the phone app."""
import json
import re
import unittest
from pathlib import Path

import testkit  # noqa: F401
import risk

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "tests_risk.json").read_text(encoding="utf-8"))
KOTLIN = HERE.parent / "phone" / "app" / "src" / "main" / "kotlin" / "app" / "viola" / "phone"


class Rule(unittest.TestCase):
    def test_what_asks(self):
        for name in CASES["ask"]:
            self.assertTrue(risk.final(name), name)

    def test_what_does_not(self):
        for name in CASES["free"]:
            self.assertFalse(risk.final(name), name)
        for name in CASES["editor_free"]:
            self.assertFalse(risk.final(name, soft=False), name)

    def test_what_the_ai_sees_in_a_picture(self):
        for name in CASES["claims_ask"]:
            self.assertTrue(risk.claims(name), name)
        for name in CASES["claims_free"]:
            self.assertFalse(risk.claims(name), name)

    def test_the_phone_has_the_same_words(self):
        text = re.search(r'TEXT = """(.*?)"""', (KOTLIN / "Words.kt").read_text(encoding="utf-8"), re.S)[1]
        self.assertEqual(text, risk.WORDS, "copy WORDS from agent/risk.py into Words.kt")


class OldPhone(unittest.TestCase):
    CHAT = "1 [text] Asha\n2 [field] hello\n3 [button] (icon at 900 900)\n4 [button] ~attach\n5 [button] Send\n6 [on] Delete later"

    def test_by_number(self):
        found = [risk.old_phone({"action": "tap", "n": n}, self.CHAT) for n in range(1, 7)]
        self.assertEqual(found, ["", "", "a button without a name", "", "Send", ""])

    def test_a_nameless_button(self):
        bin_, tap = "1 [button] (icon at 72 553)", {"action": "tap", "n": 1}
        self.assertEqual(risk.old_phone(tap, bin_), "a button without a name")
        self.assertEqual(risk.old_phone(tap, bin_, "com.instagram.basel"), "", "a tool in a video editor")
        self.assertEqual(risk.old_phone({**tap, "label": "red trash can"}, bin_, "com.instagram.basel"), "a button without a name")

    def test_an_answer_to_a_dialog(self):
        dialog = "1 [text] Delete this chat?\n2 [button] Cancel\n3 [button] OK"
        self.assertEqual([risk.old_phone({"action": "tap", "n": n}, dialog) for n in (2, 3)], ["", "OK"])

    def test_by_position_and_dragged(self):
        self.assertEqual(risk.old_phone({"action": "tap", "x": 1, "y": 2, "label": "send arrow"}, ""), "send arrow")
        self.assertEqual(risk.old_phone({"action": "tap", "x": 1, "y": 2, "label": "file 3"}, ""), "")
        self.assertEqual(risk.old_phone({"action": "drag", "n": 1, "to": 2}, "1 [button] Photo\n2 [button] Delete"), "Delete")
        self.assertEqual(risk.old_phone({"action": "tap", "n": 1}, "1 [button] Confirm", "com.instagram.basel"), "")


if __name__ == "__main__":
    unittest.main()
