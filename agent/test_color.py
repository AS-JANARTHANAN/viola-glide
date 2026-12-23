"""The Color page of an editor: boxes by name, light on a face, looks copied to other clips, and nothing lost for good."""
import os
import types
import unittest
from unittest import mock

os.environ.setdefault("VIOLA_STORE", "local")
os.environ.setdefault("VIOLA_LOCAL", "1")

from PIL import Image, ImageDraw

import app_notes
import drawn_text
import laptop_screen
import number_box as nb
import screen_agent
import screen_plan as sp
from laptop_screen import Reader

ON_COLOR = "5 [check, on] ~Color Panel"


class Numbers(unittest.TestCase):
    def test_what_is_meant(self):
        for said, now, want in (("0.05", 1, 0.05), ("+=0.05", 1.0, 1.05), ("-=2", 10, 8), ("0,5", 0, 0.5), ("75%", 0, 75), ("50+(0.5-0.25)*4", 0, 51), (0.75, None, 0.75)):
            self.assertAlmostEqual(nb.wanted(said, now), want)
        for said in ("big", "__import__('os')", "+=1", ""):
            self.assertIsNone(nb.wanted(said, None))

    def test_names(self):
        self.assertEqual(nb.name_of("Color Boost:", ""), "Color Boost")
        self.assertEqual(nb.panel_of("resolve.exe", "gain y"), "~Color Wheels")
        self.assertEqual(nb.panel_of("resolve.exe", "soft 1"), "~Window")
        self.assertEqual((nb.panel_of("resolve.exe", "zoom x"), nb.panel_of("word.exe", "size")), ("", ""))


class Light(unittest.TestCase):
    VIDEO = (100, 100, 500, 325)

    def test_the_circle_goes_on_the_face(self):
        middle = nb.on_face("resolve.exe", self.VIDEO, (280, 190, 320, 235))
        self.assertAlmostEqual(middle["Pan"], 50, 1)
        self.assertAlmostEqual(middle["Tilt"], 50, 1)

    def test_light_from_a_side_falls_on_that_side_and_is_softer(self):
        face = (280, 190, 320, 235)
        left, middle, right = (nb.on_face("resolve.exe", self.VIDEO, face, side) for side in ("left", "", "right"))
        self.assertLess(left["Pan"], middle["Pan"])
        self.assertGreater(right["Pan"], middle["Pan"])
        self.assertGreater(right["Soft 1"], middle["Soft 1"])
        for part in (left, right):  # it stays on the head: the middle of the light is on the cheek
            self.assertLessEqual(abs(part["Pan"] - middle["Pan"]), abs(nb.place("resolve.exe", self.VIDEO, 320, 212)["Pan"] - middle["Pan"]))
            self.assertLessEqual(part["Size"], middle["Size"])

    def test_flat_log_footage_is_told_from_a_finished_picture(self):
        log = Image.new("RGB", (400, 225), (80, 80, 80))
        ImageDraw.Draw(log).rectangle((60, 60, 160, 150), fill=(36, 36, 36))
        self.assertGreater(nb.tones(log)[0], nb.FLAT)
        ImageDraw.Draw(log).rectangle((60, 60, 160, 150), fill=(8, 8, 8))
        self.assertLess(nb.tones(log)[0], nb.FLAT)

    def test_bars_round_the_video_are_not_the_video(self):
        img = Image.new("RGB", (900, 300), (30, 30, 30))
        ImageDraw.Draw(img).rectangle((200, 20, 699, 279), fill=(120, 90, 60))
        left, _top, right, _bottom = nb.video_part(img, (0, 0, 900, 300))
        self.assertLessEqual(abs(left - 200) + abs(right - 700), 4)

    def test_at_can_be_a_word(self):
        self.assertEqual(sp.to_pixels({"action": "set", "at": "face right"}, 1000, 500)["at"], "face right")
        self.assertEqual(sp.to_pixels({"action": "set", "at": [500, 500]}, 1000, 500)["at"], [500, 250])

    def test_skin_is_measured_side_by_side(self):
        img = Image.new("RGB", (400, 225), (10, 10, 10))
        ImageDraw.Draw(img).rectangle((100, 50, 149, 149), fill=(140, 140, 140))
        ImageDraw.Draw(img).rectangle((150, 50, 199, 149), fill=(51, 51, 51))
        ImageDraw.Draw(img).line((100, 100, 199, 100), fill=(255, 255, 255))  # a mask drawn over it
        got = nb.skin(img, (100, 50, 200, 150))
        self.assertEqual((round(got["left"]), round(got["right"])), (55, 20))

    def test_the_gain_is_found_for_a_brightness(self):
        """A picture that answers like Resolve: brightness = 30 % times Gain, never above 100."""
        gain, sent = [1.0], []

        def put(values):
            sent.append(values)
            gain[0] = values.get("Gain Y", gain[0])
        look = Image.new("RGB", (400, 225), (90, 90, 90))
        ImageDraw.Draw(look).rectangle((60, 60, 160, 150), fill=(8, 8, 8))
        r = types.SimpleNamespace(video=((0, 0, 400, 225), look), _viewer=lambda rect: None, target=1, lit="", edits=types.SimpleNamespace(done=[]), set_many=put, stopped=lambda: False, _as_one=lambda *a: None,
                                  _skin=lambda: {k: min(100.0, v * gain[0]) for k, v in {"": 30.0, "left": 30.0, "right": 25.0}.items()})
        with mock.patch.object(laptop_screen, "window_info", return_value=("resolve.exe", "")):
            self.assertIsNone(Reader.expose(r, {"Temp": 700, "Gain Y": 9}, 48, "face left"))
            self.assertEqual(sent, [{"Temp": 700}, {"Gain Y": 1.6}])
            self.assertIn("face left 48%", r.lit)
            gain[0] = 1.0
            self.assertIsNone(Reader.expose(r, {}, 85, "face"))
            self.assertLessEqual(gain[0], 2.4)  # never a wild value
            self.assertIn("percent", Reader.expose(r, {}, "bright"))
            gain[0] = 1.0
            Reader.expose(r, {}, 80, "face right")
            self.assertLessEqual(gain[0], 1.7)  # from one side: light, not a spotlight
            r.video = ((0, 0, 400, 225), Image.new("RGB", (400, 225), (60, 60, 60)))
            sent.clear()
            self.assertIn("flat log footage", Reader.expose(r, {"Temp": 700}, 48, "face left"))
            self.assertEqual(sent, [])  # nothing was changed

    def test_a_brief_is_more_than_a_small_wish(self):
        for goal, want in (("Color grade this clip. Left side of the face warm cinematic light, right side dark", True), ("a little more light on my face", False), ("add a vignette", False)):
            self.assertEqual(app_notes.brief("resolve.exe", goal), want, goal)

    def test_play_and_stop_need_no_reading(self):
        self.assertEqual([a["keys"] for a in app_notes.at_once("resolve.exe", "Play from the beginning.")], ["k", "home", "l"])
        self.assertIsNone(app_notes.at_once("resolve.exe", "add a vignette"))
        self.assertIsNone(app_notes.at_once("chrome.exe", "stop"))

    def test_no_face_is_said(self):
        r = types.SimpleNamespace(ring=mock.Mock(), target=1, face_seen=None, video=((0, 0, 400, 225), Image.new("RGB", (400, 225), (90, 90, 90))))
        r._face_in = types.MethodType(Reader._face_in, r)
        with mock.patch.object(laptop_screen, "window_info", return_value=("resolve.exe", "")), mock.patch.object(drawn_text, "face", return_value=None):
            self.assertIn("no face", Reader._on_video(r, {"at": "face"}))


class Clips(unittest.TestCase):
    def test_a_number_that_was_missed_is_filled_in(self):
        words = [(0, 40 + 268 * i, 0, 40, 20, f"{i + 1:02}") for i in range(8) if i not in (3,)]
        with mock.patch.object(drawn_text, "READERS", [types.SimpleNamespace(words=lambda img: words if img.width == 2400 else [])]):
            self.assertEqual(drawn_text.clip_numbers(Image.new("RGB", (1200, 24))), {i + 1: 30 + 134 * i for i in range(8)})

    def test_a_clip_number_is_not_a_number_on_the_screen(self):
        act = {"action": "clip", "to": 3}
        self.assertEqual(sp.renumber(act, "3 [button] Save", "4 [button] Save"), act)
        self.assertEqual(sp.renumber({"action": "tap", "n": 3}, "3 [button] Save", "4 [button] Save")["n"], 4)

    def test_who_is_in_the_picture_decides(self):
        row = Image.new("RGB", (600, 136), (40, 40, 45))
        d = ImageDraw.Draw(row)
        for x in (65, 333):  # these two have a format written under them, the title between them doesn't
            d.rectangle((x - 40, 108, x, 116), fill=(230, 230, 230))
        d.rectangle((272, 30, 394, 98), fill=(200, 150, 120))
        middles = {1: 65, 2: 199, 3: 333}
        with mock.patch.object(drawn_text, "face", lambda img: (1, 1, 2, 2) if img.getpixel((img.width // 2, img.height // 2))[0] > 150 else None):
            which = lambda what: Reader._which(None, what, row, middles)  # noqa: E731
            self.assertEqual((which("all"), which("a-roll"), which("b-roll")), ([1, 3], [3], [1]))

    def test_the_node_that_is_selected(self):
        img = Image.new("RGB", (400, 200), (40, 40, 45))
        d = ImageDraw.Draw(img)
        d.rectangle((20, 40, 100, 110), outline=(90, 90, 90), width=2)
        self.assertIsNone(nb.outlined(img))
        d.rectangle((200, 40, 280, 110), outline=(230, 75, 60), width=2)
        x, y = nb.outlined(img)
        self.assertLessEqual(abs(x - 240) + abs(y - 75), 3)


class ForGood(unittest.TestCase):
    """A box that warns of something nobody can take back is the user's to answer."""

    def reader(self, final):
        r = mock.Mock(spec=Reader)
        r.configure_mock(final=final, mode="drive", target=1, labels={1: "Replace", 2: "Cancel"}, kinds={1: "button", 2: "button"},
                         rects={1: (500, 400, 580, 425), 2: (400, 400, 480, 425)}, needs_yes=None, aim=mock.Mock(), pressed="")
        r._is_final = lambda label, rect: Reader._is_final(r, label, rect)
        return r

    def test_the_words(self):
        for said in ("This change cannot be undone.", "This can\u2019t be undone", "will be permanently removed", "You can not be restored"):
            self.assertTrue(laptop_screen.FINAL.search(said), said)
        self.assertFalse(laptop_screen.FINAL.search("Undo the last change"))

    def test_its_button_needs_a_yes_and_the_way_out_does_not(self):
        warned = self.reader([(400, 330, 700, 360)])
        self.assertIn("needs user approval", Reader._tap(warned, 1, False))
        self.assertEqual(warned.needs_yes[0], "Replace")
        self.assertNotIn("needs user approval", str(Reader._tap(warned, 2, False)))
        self.assertNotIn("approval applies only", str(Reader._tap(warned, 1, True)))
        self.assertNotIn("needs user approval", str(Reader._tap(self.reader([]), 1, False)))


class SaidOnColor(unittest.TestCase):
    def test_only_on_that_page(self):
        for goal, act in (("Can you create a new node?", ("key", "alt+s")), ("oru pudhu node add pannu", ("key", "alt+s")), ("Add a vignette", ("effect", "Vignette")),
                          ("விக்னெட் போடு", ("effect", "Vignette")), ("go back to clip 1", ("clip", 1)), ("clip 3 ku po", ("clip", 3))):
            self.assertEqual([tuple(a.values()) for a in app_notes.quick("Resolve.exe", goal, ON_COLOR)], [act], goal)
            self.assertIsNone(app_notes.quick("Resolve.exe", goal), goal)
        for goal in ("add a vignette and a node", "remove the vignette", "delete the node", "make the size 0.75"):
            self.assertIsNone(app_notes.quick("Resolve.exe", goal, ON_COLOR), goal)

    def test_the_clip_is_not_left(self):
        home = {"action": "key", "keys": "home"}
        self.assertTrue(app_notes.astray("Resolve.exe", "more light on my face", home))
        self.assertFalse(app_notes.astray("Resolve.exe", "go to the first clip and add light", home))
        self.assertFalse(app_notes.astray("Resolve.exe", "play from the beginning", home))
        self.assertFalse(app_notes.astray("notepad.exe", "more light on my face", home))

    def test_the_notes_of_the_page(self):
        self.assertIn("alt+c", " ".join(app_notes.of("resolve.exe", "en mugathula velicham kammiya iruku")))
        self.assertNotIn("alt+c", " ".join(app_notes.of("resolve.exe", "cut here")))
        self.assertIn("alt+c", " ".join(app_notes.of("resolve.exe", "do that again", ON_COLOR)))

    def test_new_actions_are_allowed(self):
        for kind in ("set", "effect", "clip", "copy_grade"):
            self.assertIn(kind, screen_agent._ALLOWED)


if __name__ == "__main__":
    unittest.main()
