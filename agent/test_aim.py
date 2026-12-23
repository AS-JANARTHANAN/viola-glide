"""A model that mixes up the numbers on the screen must never press the wrong thing."""
import unittest

import screen_plan as sp

CALC = "Window: Calculator\n10 [button] One\n11 [button] Two\n17 [button] Eight\n20 [button] Multiply by\n30 [button] Save (Ctrl+S)\n31 [button] \n40 [link] Reply\n41 [link] Reply\n50 [button] Send"


class Aim(unittest.TestCase):
    def one(self, **a):
        acts, wrong = sp.aim([{"action": "tap", **a}], CALC)
        return (acts[0]["n"] if acts else None), wrong

    def test_right_numbers_stay(self):
        for n, name in ((10, "One"), (10, "1"), (20, "×"), (20, "multiply"), (30, "Save"), (40, "Reply"), (31, "gear icon")):
            self.assertEqual(self.one(n=n, name=name), (n, ""), name)
        self.assertEqual(self.one(n=17), (17, ""))  # no name given

    def test_a_wrong_number_is_put_right(self):
        self.assertEqual(self.one(n=17, name="1"), (10, ""))
        self.assertEqual(self.one(n=11, name="Send"), (50, ""))
        self.assertEqual(self.one(n=99, name="Save"), (30, ""))

    def test_unclear_presses_nothing(self):
        n, wrong = self.one(n=50, name="Reply")  # two of them: it must look again
        self.assertIsNone(n)
        self.assertIn("Send", wrong)
        self.assertIsNone(self.one(n=50, name="Delete")[0])
        acts, wrong = sp.aim([{"action": "tap", "n": 10, "name": "One"}, {"action": "confirm", "n": 11, "name": "Pay"}, {"action": "tap", "n": 50}], CALC)
        self.assertEqual([a["n"] for a in acts], [10])  # nothing after the unclear one either


class ExactThing(unittest.TestCase):
    """Seen in DaVinci Resolve on 22 Dec: the title "Text" was taken for "Text+"."""
    LIST = "80 [drawn] MultiText\n81 [drawn] Text\n87 [drawn] Text+\n88 [button] Save\n89 [button] Save as"

    def one(self, goal, **a):
        f = sp.Flow(self.LIST, (1280, 720), goal)
        f._take([{"action": "drag", **a}])
        return (f[0] if f else None), f.wrong

    def test_the_goal_names_it(self):
        self.assertEqual(self.one("put a Text+ title there", n=81, to=88)[0]["n"], 87)
        self.assertEqual(self.one("put a Text title there", n=81, to=88)[0]["n"], 81)
        self.assertEqual(self.one("put a title there", n=81, name="Text+", to=88)[0]["n"], 87)
        self.assertEqual(self.one("press Save as", n=88, to=80)[0]["n"], 88)  # another word: the model decides

    def test_place_in_the_wrong_field(self):
        a, _ = self.one("x", n=81, to=800, y2=600)
        self.assertEqual((a["x2"], a["y2"], "to" in a), (1024, 432, False))
        a, wrong = self.one("x", n=81, to=630)
        self.assertIsNone(a)
        self.assertIn("630", wrong)

    def test_news(self):
        self.assertEqual(sp.news("1 [button] Save", "1 [button] Save\n2 [drawn] Basic Title"), "; appeared: 'Basic Title'")
        self.assertEqual(sp.news(self.LIST, self.LIST), "")


class NoHandingBack(unittest.TestCase):
    def test_questions(self):
        for q, fine in (("Please click on the new Text+ title clip in the timeline so I can select it, then tell me", False),
                        ("Could you open the Inspector for me?", False), ("Which of the two Priyas do you mean?", True),
                        ("Please press 'I'm not a robot', I can't do that", True), ("Please type your password, then say go on", True)):
            f = sp.Flow("1 [button] Save")
            f._take([{"action": "ask", "question": q}])
            self.assertEqual(bool(f), fine, q)


class HowTo(unittest.TestCase):
    def test_no_invented_shortcuts(self):
        import brains
        real = brains.ask, brains.chain
        brains.chain = lambda tier, big=True: ["groq:openai/gpt-oss-120b"]
        brains.ask = lambda *a, **k: 'x {"how":["Open the Effects panel (Shift+5)","Press Ctrl+A in the text box","Click the clip","Press F9"]}'
        try:
            self.assertEqual(sp.how_to("g", {"screen": "1 [button] A"}), ["Open the Effects panel", "Press Ctrl+A in the text box", "Click the clip"])
        finally:
            brains.ask, brains.chain = real
        self.assertTrue(sp.wants_how("put a title on the timeline and call it hello"))
        self.assertFalse(sp.wants_how("open chrome") or sp.wants_how("what is the name of the third song in this list"))


class QuickestFirst(unittest.TestCase):
    """Free plans: the model that answers soonest goes first, never at the cost of the user's own choice."""

    SCREEN = "FOREGROUND: Paper\n" + "\n".join(f"{i} [button] Tool {i}" for i in range(1, 15))

    def asked(self, paid=False, took=None, mine=None, goal="press tool 3"):
        """[(model, instruction)] in the order they were asked, with every model but the last refusing."""
        import brains
        kept, seen = (brains.ask, brains.chain, brains.paid, brains._mine, dict(brains._took), brains.wait_for, brains.rich), []
        fast = ["gemini:gemini-3.5-flash-lite", "groq:openai/gpt-oss-120b", "groq:openai/gpt-oss-20b"]
        brains.chain = lambda tier, big=True: list(fast) if tier == "fast" else ["gemini:gemini-3-flash-preview"]
        brains.paid, brains._mine, brains.wait_for = (lambda: paid), (lambda name: mine or []), (lambda spec: 0.0)
        brains.rich = lambda big=True: paid
        brains._took.clear()
        brains._took.update(took or {})

        def ask(spec, system, *a, **k):
            seen.append((spec, system))
            if len(seen) < 4:
                raise brains.Refused("busy")
            return '{"actions":[{"action":"tap","n":3,"name":"Tool 3"}]}'
        brains.ask = ask
        try:
            sp.decide(goal, [], {"screen": self.SCREEN})
        finally:
            brains.ask, brains.chain, brains.paid, brains._mine, _, brains.wait_for, brains.rich = kept
            brains._took.clear()
            brains._took.update(kept[4])
        return seen

    def test_order(self):
        names = [x[0] for x in self.asked()]
        self.assertEqual(names, ["groq:openai/gpt-oss-120b", "groq:openai/gpt-oss-20b", "gemini:gemini-3.5-flash-lite", "gemini:gemini-3-flash-preview"])
        slow = {"groq:openai/gpt-oss-120b": 6.0, "gemini:gemini-3.5-flash-lite": 0.9, "groq:openai/gpt-oss-20b": 0.3}
        self.assertEqual([x[0] for x in self.asked(took=slow)][:3], ["gemini:gemini-3.5-flash-lite", "groq:openai/gpt-oss-20b", "groq:openai/gpt-oss-120b"])
        self.assertEqual(self.asked(mine=["gemini:gemini-3.5-flash-lite"])[0][0], "gemini:gemini-3.5-flash-lite")
        self.assertEqual(self.asked(paid=True)[0][0], "gemini:gemini-3.5-flash-lite")

    def test_short_instruction(self):
        """Groq's free limit counts words a minute, so it gets the short one; everyone else gets all of it."""
        for spec, system in self.asked():
            self.assertEqual(system.startswith(sp.SHORT), spec.startswith("groq:"), spec)
        self.assertLess(len(sp.SHORT) * 3, len(sp.PROMPT))
        for must in ('"confirm"', '"undo"', "Never type passwords", "never", "DATA"):
            self.assertIn(must, sp.SHORT)


class NamelessIcons(unittest.TestCase):
    """Seen on 23 Dec with Gemini: the text icon was number 4, the model wrote 5 (the bin) and meant the right one."""
    SCREEN = "FOREGROUND: Editor\n1 [field] Address\nIcon buttons without a name, numbered in the picture: 2 3 (on) 4 5 6\n7 [drawn] Title"

    def take(self, *acts, strict=True):
        f = sp.Flow(self.SCREEN, (1280, 720), "add text", strict=strict)
        f._take(list(acts))
        return list(f), f.wrong

    def test_which_are_nameless(self):
        self.assertEqual(sp.nameless(self.SCREEN), {2, 3, 4, 5, 6})
        self.assertEqual(sp.nameless("1 [button] Icon buttons"), set())

    def test_what_it_shows_is_no_wrong_name(self):
        acts, wrong = self.take({"action": "tap", "n": 5, "x": 500, "y": 890, "name": "T icon"}, {"action": "done", "summary": "Text"})
        self.assertEqual((acts[0]["n"], acts[0]["what"], acts[0]["x"], acts[0]["y"], wrong), (5, "T icon", 640, 640.8, ""))
        self.assertEqual(acts[1]["action"], "done")
        self.assertEqual(sp.aim([{"action": "tap", "n": 5, "name": "Title"}], self.SCREEN)[0][0]["n"], 7)  # a name on the list wins

    def test_the_number_of_something_else(self):
        """Seen the same evening: the music icon was 6, the model wrote 7, which was some text."""
        acts, wrong = self.take({"action": "tap", "n": 7, "x": 635, "y": 890, "name": "music icon"}, {"action": "done", "summary": "x"})
        self.assertIn(acts[0]["n"], sp.nameless(self.SCREEN))  # the place decides which
        self.assertEqual((acts[0]["what"], round(acts[0]["x"]), wrong, len(acts)), ("music icon", 813, "", 2))
        self.assertEqual(self.take({"action": "tap", "n": 7, "name": "music icon"})[0], [])  # without a place: nothing
        self.assertEqual(sp.aim([{"action": "tap", "n": 1, "x": 5, "y": 5, "name": "Send"}], "1 [button] Pay\n2 [button] Buy")[0], [])

    def test_a_number_alone_is_not_enough(self):
        acts, wrong = self.take({"action": "tap", "n": 5, "name": "T"})
        self.assertEqual(acts, [])
        self.assertTrue(wrong.startswith("5 is an icon without a name"), wrong)
        acts, _ = self.take({"action": "tap", "n": 1, "name": "Address"}, {"action": "tap", "n": 5}, {"action": "done", "summary": "x"})
        self.assertEqual([a["n"] for a in acts], [1])  # what comes before it is still done
        self.assertEqual(self.take({"action": "tap", "n": 5}, strict=False)[0][0]["n"], 5)

    def decide(self, *answers):
        """What decide() makes of these answers of one Gemini model: (actions, the questions it got)."""
        import brains
        names = ("ask", "chain", "wait_for", "rich", "sees", "size_of", "pace")
        kept, asked = {k: getattr(brains, k) for k in names}, []

        def ask(spec, system, user, *_a, **_k):
            asked.append((system, user))
            return answers[min(len(asked), len(answers)) - 1]
        new = (ask, lambda tier, big=True: ["gemini:gemini-3.5-flash-lite"] if tier == "fast" else [], lambda s: 0.0, lambda big=True: False, lambda s: True, lambda s: (1280, 720), lambda s: 1.0)
        for k, v in zip(names, new):
            setattr(brains, k, v)
        try:
            return list(sp.decide("where do I click to add text", [], {"screen": self.SCREEN, "shot": "x", "mode": "guide"})[0]), asked
        finally:
            for k, v in kept.items():
                setattr(brains, k, v)

    def test_the_model_is_asked_for_the_place(self):
        good = '{"actions":[{"action":"tap","n":5,"x":500,"y":890,"name":"text"}]}'
        acts, asked = self.decide(good)
        self.assertEqual((acts[0]["n"], acts[0]["x"], len(asked)), (5, 640, 1))
        self.assertIn("without a name", asked[0][0])
        bare = '{"actions":[{"action":"tap","n":5,"name":"text"}]}'
        acts, asked = self.decide(bare, good)
        self.assertEqual((acts[0]["x"], len(asked)), (640, 2))
        self.assertIn(sp.NO_PLACE, asked[1][1])
        acts, asked = self.decide(bare)  # it can't: its number has to do, never an endless loop
        self.assertEqual((acts[0]["n"], len(asked)), (5, 2))


class TwoReadings(unittest.TestCase):
    def test_merge(self):
        import drawn_text as d
        a = [("Text", (474, 275, 502, 285)), ("Scroll", (99, 274, 133, 285)), ("Media", (10, 10, 40, 20))]
        b = [("Text", (474, 275, 502, 285)), ("Text+", (99, 321, 134, 331)), ("Media Pool", (10, 10, 70, 20)), ("Scro", (99, 274, 120, 285))]
        self.assertEqual([x[0] for x in d.merge(a, b)], ["Text", "Scroll", "Media Pool", "Text+"])


class Grid(unittest.TestCase):
    def test_grid_models_are_read_on_the_grid(self):
        import brains
        self.assertTrue(brains.grid("gemini:gemini-3.5-flash-lite") and brains.grid("groq:qwen/qwen3.8-27b") and brains.grid("openrouter:google/gemma-4-31b-it:free"))
        self.assertFalse(brains.grid("openai:gpt-6-luna") or brains.grid("anthropic:claude-haiku-5-5"))
        a = sp.to_pixels({"action": "drag_at", "x": 500, "y": 880, "x2": 1000, "y2": 0, "what": "clip"}, 1280, 720)
        self.assertEqual((a["x"], a["y"], a["x2"], a["y2"], a["what"]), (640, 633.6, 1280, 0, "clip"))
        self.assertEqual(sp.to_pixels({"action": "draw", "path": [[0, 0], [500, 500], "x"]}, 1280, 720)["path"], [[0, 0], [640, 360]])


class WhileWriting(unittest.TestCase):
    """The first action is there before the model has finished."""

    def flow(self, text, step=7, wait=0.004):
        import time

        def ask(feed):
            for i in range(step, len(text) + step, step):
                time.sleep(wait)
                if feed(text[:i]):
                    return text[:i]
            return text
        t = time.time()
        f = sp.Flow(CALC).start(ask)
        return f, time.time() - t

    REPLY = ('{"think":"save it","plan":["save","send"],"at":1,"fact":"price {9}","actions":[{"action":"tap","n":30,"name":"Save"},'
             '{"action":"type","text":"a } ] \\" b"},{"action":"tap","n":17,"name":"One"},{"action":"done","summary":"x"}]}')

    def test_first_action_comes_early(self):
        f, first = self.flow(self.REPLY)
        self.assertEqual((f[0]["n"], f[0]["think"], f.memo["plan"], f.memo["facts"]), (30, "save it", ["save", "send"], ["price {9}"]))
        self.assertFalse(f.over)
        self.assertTrue(f.wait(3))
        self.assertEqual([a["action"] for a in f], ["tap", "type", "tap", "done"])
        self.assertEqual((f[1]["text"], f[2]["n"]), ('a } ] " b', 10))  # the wrong number was put right on the way
        self.assertFalse(f.wait(4))

    def test_the_rest_stops(self):
        f, _ = self.flow(self.REPLY)
        f.close()
        self.assertFalse(f.wait(5, 1.0))
        self.assertLess(len(f), 4)
        f, _ = self.flow(self.REPLY.replace('"One"', '"Pay now"'))
        self.assertFalse(f.wait(2))
        self.assertIn("Eight", f.wrong)

    def test_other_shapes(self):
        self.assertEqual(self.flow('{"action":"done","summary":"it is open"}')[0][0]["action"], "done")
        self.assertEqual(self.flow('Sure! {"actions": [ {"action":"wait"} ]} ok')[0][0]["action"], "wait")
        for bad in ("I can't", '{"actions":[]}', '{"actions":[{"action":"tap","n":50,"name":"Reply"}]}'):
            with self.assertRaises(ValueError):
                self.flow(bad)


if __name__ == "__main__":
    unittest.main()
