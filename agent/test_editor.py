"""Crowded programs (video, audio, 3D): the model is told what matters there, and a run of shortcuts stays quick."""
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("VIOLA_STORE", "local")
os.environ.setdefault("VIOLA_LOCAL", "1")

import app_notes
import brains
import screen_agent
import screen_eye
import screen_plan as sp
from laptop_screen import Reader, Session

ROWS = ["Window: Editor (editor)", "1 [menu] File"] + [f"{i} [text] Label {i}" for i in range(2, 150)] + [
    "150 [check] ~Color Page", "Icon buttons without a name, numbered in the picture: 151 152", "160 [drawn, top left] Text+", "161 [drawn, bottom left] Text+",
    "162 [drawn] Titles"]


class Told(unittest.TestCase):
    def test_a_crowded_window_loses_its_labels_first(self):
        said = sp.compact("\n".join(ROWS))
        for line in ("1 [menu] File", "150 [check] ~Color Page", "160 [drawn, top left] Text+", "161 [drawn, bottom left] Text+", "162 [drawn] Titles"):
            self.assertIn(line, said)
        self.assertIn("151 152", said)
        self.assertLessEqual(len(said.splitlines()), 112)

    def test_a_page_is_still_cut_at_its_end(self):
        said = sp.compact("\n".join(["Window: Page"] + [f"{i} [link] Story {i}" for i in range(1, 200)]))
        self.assertTrue(said.endswith("(more below: scroll)"))
        self.assertIn("5 [link] Story 5", said)

    def test_same_names_keep_their_numbers_when_nothing_moved(self):
        old = "3 [button] Reset\n4 [button] Reset\n5 [button] Save"
        self.assertEqual(sp.renumber({"n": 4}, old, old), {"n": 4})
        self.assertIsNone(sp.renumber({"n": 4}, old, "3 [button] Reset\n4 [button] Reset\n5 [button] Reset"))

    def test_notes_reach_the_model(self):
        seen = {}

        def ask(spec, system, user, *a, feed=None, **k):
            seen["user"] = user
            feed('{"actions":[{"action":"key","keys":"ctrl+b"}]}')
            return ""
        with mock.patch.object(brains, "ask", ask), mock.patch.object(brains, "chain", lambda tier, big=True: ["groq:x"]):
            sp.decide("cut here", [], {"screen": "1 [button] A", "notes": app_notes.of("Resolve.exe")})
        self.assertIn("shift+f12", seen["user"])
        self.assertEqual(app_notes.of("notepad.exe"), [])


class Hands(unittest.TestCase):
    def test_a_click_beside_a_painted_name_goes_to_it(self):
        r = types.SimpleNamespace(kinds={1: "drawn", 2: "drawn"}, labels={1: "clipl .mp4", 2: "clip2.mp4"},
                                  rects={1: (222, 222, 285, 238), 2: (335, 222, 398, 238)})
        beside = lambda what, x, y: Reader._beside(r, what, x, y)  # noqa: E731
        self.assertEqual(beside("clip1.mp4 in the Media Pool", 326, 190), 253)
        self.assertEqual(beside("clip2.mp4", 360, 190), 360)  # on it already
        self.assertEqual(beside("the play button", 326, 190), 326)
        self.assertEqual(beside("clip1.mp4 on the timeline", 326, 800), 326)  # another place

    def test_shortcuts_in_a_row(self):
        run = screen_agent._by_keys
        acts = [{"action": "tap", "n": 1}, {"action": "key", "keys": "ctrl+a"}, {"action": "type", "text": "1"}, {"action": "tap", "n": 2}]
        self.assertEqual([run(acts, i) for i in range(4)], [True, True, False, False])
        self.assertFalse(run([{"action": "drag", "n": 1, "to": 2}, {"action": "key", "keys": "delete"}], 0))
        self.assertFalse(run([{"action": "key", "keys": "="}, {"action": "type", "n": 4, "text": "x"}], 0))  # that number needs the screen


class Said(unittest.TestCase):
    """What is said over and over while editing needs no model, and only in the program where it means that."""

    def test_playback_and_pages(self):
        keys = lambda goal, app="Resolve.exe": [a["keys"] for a in app_notes.quick(app, goal) or []]  # noqa: E731
        self.assertEqual(keys("Play from the beginning."), ["k", "home", "l"])
        self.assertEqual(keys("Keep playing."), ["k", "l"])
        self.assertEqual(keys("Stop."), ["k"])
        self.assertEqual(keys("Go back to timeline."), ["shift+4"])
        self.assertEqual(keys("Go back to the Color tab"), ["shift+6"])
        for longer in ("Go into the color node for the first clip", "stop the title from moving", "play with the colours"):
            self.assertEqual(keys(longer), [], longer)
        self.assertEqual(keys("Stop.", "chrome.exe"), [])

    def stopped(self, app, **job):
        cur = types.SimpleNamespace(**{"goal": "", "acts": None, "result": "", "thread": None, **job})
        live = types.SimpleNamespace(lap=types.SimpleNamespace(latest={"pkg": app}))
        with mock.patch.object(screen_agent, "_live", live), mock.patch.dict(screen_agent._now, laptop=cur), \
                mock.patch.object(screen_agent, "_asking", lambda: None), mock.patch.object(screen_agent, "_caption"), \
                mock.patch.object(screen_agent, "_drop") as drop, mock.patch.object(screen_agent, "glide", return_value="") as told:
            screen_agent._typed({"text": "Stop."})
        return drop.called, told.called

    def test_stop_pauses_the_video_only_when_no_task_runs(self):
        self.assertEqual(self.stopped("Resolve.exe"), (False, True))
        self.assertEqual(self.stopped("Resolve.exe", goal="cut it"), (True, False))
        self.assertEqual(self.stopped("chrome.exe"), (True, False))


class Files(unittest.TestCase):
    def test_a_file_that_is_just_being_read_is_replaced_a_moment_later(self):
        with mock.patch.object(screen_agent.os, "replace", side_effect=[PermissionError, PermissionError, None]) as swap:
            screen_agent._swap("a", "b")
        self.assertEqual(swap.call_count, 3)


class Between(unittest.TestCase):
    """A step that only shortcuts follow is answered without reading the screen, unless nothing happened and that matters."""

    def answer(self, moved, **c):
        s, sent = types.SimpleNamespace(last_out={"screen": "1 [button] A", "fid": 7, "zoom": {}}, user_seq=3, user_activity="", ran={}), []
        s._post = sent.append
        return Session._pass_on(s, {"id": "b", **c}, moved, 0.0), sent

    def test_answered_at_once(self):
        ok, sent = self.answer(True, action="key", keys="ctrl+b")
        self.assertTrue(ok)
        self.assertEqual((sent[0]["cmd_id"], sent[0]["fid"], sent[0]["moved"], sent[0]["user_seq"]), ("b", 7, True, 3))
        self.assertNotIn("zoom", sent[0])
        self.assertTrue(self.answer(False, action="key", keys="home")[0])  # at the start already

    def test_a_cut_that_did_nothing_is_looked_at(self):
        self.assertEqual(self.answer(False, action="key", keys="ctrl+b"), (False, []))
        self.assertEqual(self.answer(False, action="click_at", x=1, y=1), (False, []))


class Gemini(unittest.TestCase):
    def body(self, model, tier, smart=False):
        with mock.patch.object(brains, "tiers", lambda: {"gemini": tier}), mock.patch.object(brains.oai_tools, "key", lambda p: "k"):
            return brains._body("gemini", model, "s", "u", [], True, smart, 100)[2]

    def test_paid_is_served_first_and_thinks_as_little_as_it_can(self):
        self.assertEqual(self.body("gemini-helium", "paid")["serviceTier"], "priority")
        self.assertNotIn("serviceTier", self.body("gemini-3.5-flash-lite", "free"))
        level = lambda *a: self.body(*a)["generationConfig"]["thinkingConfig"]["thinkingLevel"]  # noqa: E731
        self.assertEqual((level("gemini-helium", "paid"), level("gemini-3.8-flash", "paid")), ("minimal", "low"))
        self.assertEqual(brains._fits('400 Unknown name "serviceTier"', {"serviceTier": "priority"}, set()), "serviceTier")

    def test_kinds(self):
        self.assertFalse(brains.KIND["fast"].search("gemini-3.8-flash"))
        self.assertTrue(brains.KIND["fast"].search("gpt-5.4-mini"))


class Qt(unittest.TestCase):
    def test_only_what_can_be_seen(self):
        """Entries of a closed drop-down and what is scrolled out of its panel are listed by Qt, but nobody can press them."""
        def el(kind, name, rect, kids=(), state=3):
            values = {30003: kind, 30005: name, 30022: False, 30070: state}
            box = types.SimpleNamespace(left=rect[0], top=rect[1], right=rect[2], bottom=rect[3])
            inside = types.SimpleNamespace(Length=len(kids), GetElement=lambda i: kids[i])
            return types.SimpleNamespace(CachedBoundingRectangle=box, GetCachedPropertyValue=values.get, GetCachedChildren=lambda: inside)
        fonts = el(50003, "Font", (610, 20, 690, 40), [el(50007, "Arial", (0, 40, 80, 60))], state=0)
        panel = el(50026, "", (600, 0, 700, 100), [fonts, el(50000, "Reset", (610, 60, 690, 80)), el(50004, "Size", (610, 300, 690, 320))])
        root = el(50032, "Editor", (0, 0, 1000, 600), [panel, el(50000, "Play", (10, 500, 60, 540))])
        self.assertEqual([x.name for x in screen_eye._qt_nodes(root, 99) if x.name], ["Font", "Reset", "Play"])


if __name__ == "__main__":
    unittest.main()
