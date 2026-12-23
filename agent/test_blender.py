"""Glide's hand in Blender: which scripts may run, how the answer comes back, what is said without a model. No Blender needed."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app_notes
import blender_work as work


class Check(unittest.TestCase):
    def test_scene_work_is_allowed(self):
        for code in ("camera('face')", "import bpy\nbpy.ops.mesh.primitive_uv_sphere_add(location=(3, 0, 0))", "motion('roar', 40, 120)", "for _ in range(3):\n    print(_)",
                     "bpy.context.object.location.x += 3", "picture('one')", "import math, random\nfrom mathutils import Vector"):
            self.assertEqual(work.check(code), "", code)

    def test_files_programs_and_settings_are_not(self):
        for code in ("import os", "import subprocess as s", "from bpy import utils", "from bpy import ops", "from random import _os", "open('x')", "eval('1')", "getattr(bpy, 'app')",
                     "().__class__", "bpy.app.handlers.save_post.append(f)", "bpy.ops.wm.save_mainfile()", "bpy.ops.render.render()", "x = bpy.ops\nx.wm.quit_blender()", "x = bpy.ops.render\nx.render()",
                     "bpy.data.images.load('x')", "bpy.context.scene.render.filepath = 'C:/x'", "f(filepath='x')", "bpy.context.window_manager.clipboard", "print('{0.__class__}'.format(1))",
                     "match 1:\n    case object(__class__=c):\n        print(c)", "bpy.context.object.driver_add('location')", "__builtins__", "bpy.context.preferences.view", "_folder()", "x = ("):
            self.assertNotEqual(work.check(code), "", code)


class Wipe(unittest.TestCase):
    def test_nothing_is_deleted_unasked(self):
        for code in ("bpy.ops.object.select_all(action='SELECT')\nbpy.ops.object.delete()", "bpy.data.objects.remove(o)", "for o in list(bpy.data.objects):\n    bpy.data.objects.remove(o)"):
            self.assertIn("didn't ask", work.wipes(code, "make a wooden table"), code)
            self.assertEqual(work.wipes(code, "delete the table and make a chair"), "")
            self.assertEqual(work.wipes(code, "மேசையை அழிச்சிடு"), "")
        self.assertEqual(work.wipes("start_empty()\nblock('Top', (1, 1, .1))\nobj.modifiers.remove(m)", "make a table"), "")


class Answer(unittest.TestCase):
    def test_a_script_runs_and_its_answer_is_read(self):
        def blender(line):
            start = Path(line.split('"')[1])
            compile(start.read_text(encoding="utf-8"), "start", "exec")
            text = (start.parent / "viola_body.py").read_text(encoding="utf-8")
            compile(text, "body", "exec")
            cid = text.split('"id": \'')[1][:8]
            (start.parent / "viola_answer.json").write_text(json.dumps({"id": cid, "error": "", "out": "hello\n", "scene": "3 objects"}), encoding="utf-8")

        self.assertEqual(work.run("print('hello')", blender, most=3), (None, "it printed: hello. The scene now: 3 objects"))

    def test_the_next_script_is_handed_over_without_typing(self):
        import threading
        import time

        folder, stop = Path(tempfile.gettempdir()), threading.Event()

        def answer(cid):
            (folder / "viola_on.txt").write_text(cid, encoding="utf-8")
            (folder / "viola_answer.json").write_text(json.dumps({"id": cid, "error": "", "out": "", "scene": cid}), encoding="utf-8")

        def blender(line):  # typed: it answers, and listens from now on
            cid = (folder / "viola_go.py").read_text(encoding="utf-8").split("me='")[1][:8]
            answer(cid)
            threading.Thread(target=listen, args=(folder / f"viola_next_{cid}.txt",), daemon=True).start()

        def listen(path):
            seen = ""
            while not stop.is_set():
                new = path.read_text(encoding="utf-8") if path.exists() else ""
                if new and new != seen:
                    seen = new
                    answer(new)
                time.sleep(.01)

        typed = []
        try:
            for _ in range(3):
                err, now = work.run("x = 1", lambda line: (typed.append(line), blender(line))[1], most=3, window=77)
                self.assertIsNone(err)
            self.assertEqual(len(typed), 1)
            self.assertTrue(work.listens(77))
            self.assertFalse(work.listens(78))
            stop.set()
            time.sleep(.05)
            work.run("x = 1", lambda line: typed.append(line) or "gone", most=1, window=77)  # it doesn't listen any more: typed again
            self.assertEqual(len(typed), 2)
        finally:
            stop.set()
            work._open.clear()

    def test_an_old_answer_does_not_count(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "a.json"
            path.write_text('{"id": "old"}', encoding="utf-8")
            self.assertIsNone(work.answer_of(path, "new"))
            path.write_text('{"id": "ne', encoding="utf-8")
            self.assertIsNone(work.answer_of(path, "new"))

    def test_a_line_that_did_not_arrive_is_typed_again_once(self):
        typed = []
        with mock.patch.object(work, "STARTS", 0.05):
            err, _ = work.run("x = 1", lambda line: typed.append(line), most=2)
        self.assertEqual(len(typed), 2)
        self.assertIn("didn't take", err)

    def test_stop_refusal_and_silence(self):
        self.assertIn("Refused", work.run("import os", lambda line: self.fail("must not be typed"))[0])
        self.assertIn("Stopped", work.run("x = 1", lambda line: None, stopped=lambda: True)[0])
        self.assertIn("didn't answer", work.run("x = 1", lambda line: None, most=0.1)[0])


class Said(unittest.TestCase):
    def test_camera_words_need_no_model(self):
        for said, want in (("camera closer", "closer=.2"), ("move the camera a little lower", "higher=-1.6"), ("camera ah konjam mela po", "higher=1.6"),
                           ("கேமராவை கீழே கொண்டு போ", "higher=-1.6"), ("bring the camera to the left", "right=-2"), ("camera thalli vai", "closer=-.25")):
            act = app_notes.quick("blender.exe", said)
            self.assertIn(want, act[0]["text"], said)
            self.assertEqual(work.check(act[0]["text"]), "")

    def test_a_wish_with_more_in_it_goes_to_the_model(self):
        for said in ("make the dragon roar", "camera closer to the face and slower", "suggest a motion"):
            self.assertIsNone(app_notes.quick("blender.exe", said), said)

    def test_the_notes_are_there_before_blender_is_in_front(self):
        self.assertIn("open_app", app_notes.ahead("Open Blender and add a cube")[0])
        self.assertEqual(app_notes.ahead("open my mail"), [])


class LongScripts(unittest.TestCase):
    """What small models write when the action is a whole script."""

    def test_line_breaks_and_quotes_that_are_not_json(self):
        import screen_plan

        raw = '{"actions":[{"action":"script","text":"a = \\\'q\\\'\nb = 1","say":"Done."},{"action":"done","summary":"ok"}]}'
        with self.assertRaises(ValueError):
            json.loads(raw)
        whole = [{"action": "script", "text": "a = 'q'\nb = 1", "say": "Done."}, {"action": "done", "summary": "ok"}]
        self.assertEqual([{k: v for k, v in x.items() if k != "think"} for x in screen_plan._parse(raw)], whole)

        def ask(feed):
            for i in range(1, len(raw) + 1):
                feed(raw[:i])
            return raw
        flow = screen_plan.Flow("")
        flow.start(ask)
        self.assertTrue(flow.wait(1))
        self.assertEqual([{k: v for k, v in x.items() if k != "think"} for x in flow], whole)

    def test_a_described_dragon_is_never_the_ready_made_one(self):
        ready = lambda goal: "dragon_scene(" in " ".join(app_notes.of("blender.exe", goal))
        for goal in ("make a dragon in blender step by step, dark green with long horns", "make a sea dragon", "oru neela dragon pannu", "a dragon with a very long neck", "பச்சை டிராகன் பண்ணு"):
            self.assertFalse(ready(goal), goal)
            self.assertIn("begin_creature", app_notes.blender_no(goal, {"action": "script", "text": "dragon_scene()"}), goal)
        for goal in ("make a dragon", "create a detailed dragon scene", "make a green cup"):
            self.assertTrue(ready(goal), goal)
            self.assertEqual(app_notes.blender_no(goal, {"action": "script", "text": "dragon_scene()"}), "", goal)
        self.assertTrue(app_notes.blender_no("make a dragon", {"action": "key", "keys": "shift+f11"}))
        self.assertEqual(app_notes.blender_no("save the file", {"action": "key", "keys": "ctrl+s"}), "")

    def test_a_creature_is_built_in_steps(self):
        import screen_plan

        code = "begin_creature('dragon', neck=1.2)\nadd('legs')\nadd('horns', horns=1.4)\ncamera('hero')"
        acts = screen_plan.in_steps([{"action": "script", "text": code, "say": "Your dragon stands."}])
        self.assertEqual([a["think"] for a in acts], ["Shaping the body", "Adding head", "Adding legs", "Adding horns", "Adding wings", "Adding spikes", "Adding scales", "Moving the camera"])
        self.assertEqual([bool(a["say"]) for a in acts], [False] * 7 + [True])
        self.assertEqual([a["think"] for a in screen_plan.in_steps([{"action": "script", "text": code, "say": "x"}], "only the body with legs and horns first")],
                         ["Shaping the body", "Adding legs", "Adding horns", "Moving the camera"])
        self.assertNotIn("add('wings')", [c for c, _n in work.steps("begin_creature('serpent')\nadd('head')")])
        self.assertEqual(work.steps("x = 2\nadd('legs')\nadd('head')"), [])
        self.assertEqual(len(work.steps("import bpy\nstart_empty()\nbegin_creature('drake')\nadd('legs')\nsay('done')")), 6)
        self.assertEqual(work.steps("camera('face')\nmotion('roar')"), [])
        act = screen_plan.in_steps([{"action": "script", "text": "reshape(horns=2.0)\nsay=\"Made its horns longer.\""}])[0]
        self.assertEqual((act["text"], act["say"]), ("reshape(horns=2.0)", "Made its horns longer."))

    def test_the_kit_has_what_the_notes_promise(self):
        import ast
        import re

        kit = {n.name for n in ast.parse(Path(work.KIT).read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef)}
        for name in ("begin_creature", "add", "reshape", "take_away", "finish_creature", "about", "go_to", "use_camera", "camera", "camera_move", "motion", "dragon_scene", "sky", "studio", "render_film"):
            self.assertIn(name, kit)
            self.assertTrue(any(re.search(rf"\b{name}\b", x) for x in app_notes.BLENDER), name)
        self.assertEqual(work.check("begin_creature('dragon', neck=1.2)\nadd('legs')\nreshape(colour=(.1, .3, .1))"), "")

    def test_undo_runs_from_inside(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            for word in ("undo", "redo"):
                line, _answer, cid = work.prepare(word, Path(d))
                text = Path(d, "viola_body.py").read_text(encoding="utf-8")
                compile(text, "body", "exec")
                self.assertIn(f"bpy.ops.ed.{word}()", text)
                self.assertIn(cid, text)
                self.assertTrue(line.startswith("exec(open("))


if __name__ == "__main__":
    unittest.main()
