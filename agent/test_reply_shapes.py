"""The actions in a model's reply, however it wraps them: a list, one alone, inside prose, or a little broken."""
import unittest

import testkit
import screen_plan as sp


class Shapes(unittest.TestCase):
    def acts(self, text, memo=None):
        return [(a["action"], a.get("n")) for a in sp._parse(text, memo)]

    def test_forms(self):
        for text in ('{"think":"x","actions":[{"action":"tap","n":1}]}', '{"action":"tap","n":1}', '[{"action":"tap","n":1}]', 'Sure!\n```json\n{"actions":[{"action":"tap","n":1}]}\n```', '{"actions":[null,"x",{"n":2},{"action":"tap","n":1}]}'):
            self.assertEqual(self.acts(text), [("tap", 1)], text)

    def test_finished(self):
        for text in ('{"done":"It is there."}', '{"summary":"It is there."}', '{"actions":[{"summary":"It is there."}]}'):
            self.assertEqual(sp._parse(text)[0]["summary" if "done" not in text else "summary"], "It is there.")
            self.assertEqual(self.acts(text)[0][0], "done")

    def test_line_breaks_and_wrong_backslashes(self):
        got = sp._parse('{"actions":[{"action":"type","text":"it\\\'s\nfine"}]}')
        self.assertEqual(got[0]["text"], "it's\nfine")

    def test_nothing_in_it(self):
        self.assertEqual(sp._parse("I can't do that."), [])
        with self.assertRaises(ValueError):
            sp._parse('{"actions": oops}')

    def test_at_most_twelve(self):
        self.assertEqual(len(self.acts('{"actions":[' + ",".join(['{"action":"back"}'] * 20) + "]}")), 12)

    def test_plan_and_facts(self):
        memo = {}
        sp._parse('{"plan":["a","b"],"at":2,"fact":"price 40","actions":[]}', memo)
        sp._parse('{"fact":["price 40","name Asha"],"at":0,"actions":[]}', memo)
        self.assertEqual(memo, {"plan": ["a", "b"], "at": 2, "facts": ["price 40", "name Asha"]})
        for i in range(30):
            sp._keep(memo, fact=f"f{i}")
        self.assertEqual((len(memo["facts"]), memo["facts"][-1]), (20, "f29"))


if __name__ == "__main__":
    unittest.main()
