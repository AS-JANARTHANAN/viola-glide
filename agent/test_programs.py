"""Programs Glide was never told about: their shortcuts are learned from their own menus. Nothing touches the screen."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app_keys
import app_notes
import laptop_screen
import screen_plan


class Learned(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for name, value in (("FILE", Path(self.dir.name) / "app_keys.json"), ("_seen", {})):
            p = mock.patch.object(app_keys, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_keys_as_programs_write_them(self):
        for name, said, want in (("Split Clip\tCtrl+B", "", ("Split Clip", "ctrl+b")), ("Render", "F6", ("Render", "f6")), ("Save As...  Ctrl+Shift+S", "", ("Save As...", "ctrl+shift+s")),
                                 ("Preview F5", "", ("Preview", "f5")), ("Copy", "Ctrl + C", ("Copy", "ctrl+c")), ("Open Recent", "", ("Open Recent", "")),
                                 ("Vitamin C", "", ("Vitamin C", "")), ("Help", "Press the big one", ("Help", ""))):
            self.assertEqual(app_keys.keys_of(name, said), want)

    def test_a_menus_own_letters_are_no_shortcut(self):
        for access, want in (("Ctrl+4", "ctrl+4"), ("F9", "f9"), ("F", ""), ("Alt, F", ""), ("Alt+F, O", "")):
            self.assertEqual(app_keys.keys_of("Top", "", access), ("Top", want))

    def test_kept_for_each_program_and_the_fitting_ones_first(self):
        app_keys.learn("cad.exe", {"New File": "ctrl+n", "Render": "f6", "Export as STL...": "f7"})
        app_keys.learn("other.exe", {"Quit": "ctrl+q"})
        app_keys._seen.clear()  # a new start of Viola
        self.assertTrue(app_keys.of("CAD.exe", "export it as an stl file").startswith("Export as STL = f7"))
        self.assertNotIn("Quit", app_keys.of("cad.exe", "x"))
        self.assertEqual(app_keys.of("unknown.exe", "x"), "")
        self.assertEqual(set(json.loads(app_keys.FILE.read_text(encoding="utf-8"))), {"cad.exe", "other.exe"})

    def test_a_full_list_forgets_the_oldest(self):
        app_keys.learn("a.exe", {f"Command {i}": f"ctrl+{chr(97 + i % 26)}" for i in range(app_keys.MOST + 20)})
        self.assertEqual(len(app_keys._all()["a.exe"]), app_keys.MOST)

    def test_the_model_gets_them(self):
        asked = {}

        def race(ready, one, **_k):
            one(ready[0])

        def ask(_spec, _system, user, *_a, **_k):
            asked["user"] = user
            raise screen_plan.brains.Refused("enough")
        with mock.patch.multiple(screen_plan.brains, chain=lambda kind, big=True: ["x:y"], paid=lambda: True, sees=lambda s: False, wait_for=lambda s: 0, race=race, ask=ask, grid=lambda s: False), \
                self.assertRaises(RuntimeError):
            screen_plan.decide("render it", [], {"screen": "1 [button] A", "keys": "Render = f6", "manual": ["cut ctrl+k"]})
        self.assertIn("best way: Render = f6", asked["user"])
        self.assertIn("  - cut ctrl+k", asked["user"])


class Manuals(unittest.TestCase):
    def test_every_key_in_the_notes_can_be_pressed(self):
        for app, notes in app_notes.MANUAL.items():
            for keys in re.findall(r"\b(?:(?:ctrl|alt|shift)\+)+(?:\w+|/)|\bf\d{1,2}\b", " ".join(notes)):
                self.assertNotIn("Refused", laptop_screen.key_sequence(keys), f"{app}: {keys}")

    def test_only_known_programs_have_one(self):
        self.assertTrue(app_notes.manual("AfterFX.exe"))
        self.assertTrue(app_notes.of("Blender.exe"))  # its own notes, not key hints
        self.assertEqual(app_notes.manual("somethingnew.exe"), [])


if __name__ == "__main__":
    unittest.main()
