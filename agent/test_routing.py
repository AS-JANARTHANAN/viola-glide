"""Gemini and Groq are the base; ChatGPT or a paid key only takes the complex tasks. No request leaves the PC."""
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ.update(VIOLA_STORE="local", VIOLA_LOCAL="1", VIOLA_KEYS="file")
os.environ.setdefault("VIOLA_DATA", tempfile.mkdtemp(prefix="viola-routing-"))

import app_notes
import brains
import hear
import keycheck
import screen_plan as sp
import viola_local as local

BASE = {"gemini": "free", "groq": "free"}
PLAN = {"chatgpt": "paid", **BASE}
SCREEN = "Window: Notes\n" + "\n".join(f"{i} [button] Thing {i}" for i in range(1, 20))
CHROME, RESOLVE = {"pkg": "chrome.exe", "screen": SCREEN}, {"pkg": "resolve.exe", "screen": SCREEN}


def having(tiers):
    return mock.patch.object(brains, "tiers", lambda: dict(tiers))


class Order(unittest.TestCase):
    def setUp(self):
        brains._cool.clear()
        brains._took.clear()

    def first(self, tiers, big):
        with having(tiers):
            return brains.chain("fast", big)[0].partition(":")[0]

    def test_small_tasks_stay_with_the_base(self):
        self.assertIn(self.first(PLAN, False), brains.NEEDED)
        self.assertIn(self.first({"openai": "paid", **BASE}, False), brains.NEEDED)
        self.assertIn(self.first({"anthropic": "paid", **BASE}, False), brains.NEEDED)

    def test_complex_ones_go_to_the_stronger_model(self):
        self.assertEqual(self.first(PLAN, True), "chatgpt")
        self.assertEqual(self.first({"anthropic": "paid", **BASE}, True), "anthropic")
        self.assertIn(self.first(BASE, True), brains.NEEDED)

    def test_pictures_with_every_step_only_for_paid_models(self):
        with having(PLAN):
            self.assertTrue(brains.rich(True))
            self.assertFalse(brains.rich(False))
            for spec in brains.chain("fast") + brains.chain("smart"):
                if spec.startswith("chatgpt"):
                    brains._cool[spec] = time.time() + 60  # its limit is reached: the base takes over, the way it works best
            self.assertFalse(brains.rich(True))

    def asked(self, goal, state, tiers, past=()):
        """(the model that was asked first, whether it got a picture, the words it got)"""
        seen = []

        def ask(spec, system, user, shots=(), *a, **k):
            seen.append((spec.partition(":")[0], bool(shots), user))
            return '{"think":"x","actions":[{"action":"tap","n":2,"name":"Thing 2"}]}'
        with having(tiers), mock.patch.object(brains, "ask", ask), mock.patch.object(brains, "size_of", lambda s: (800, 600)):
            sp.decide(goal, list(past), {**state, "shot": "x"})
        return seen[0]

    def test_a_step(self):
        who, picture, _ = self.asked("rename the note", CHROME, PLAN)
        self.assertIn(who, brains.NEEDED)
        self.assertFalse(picture)
        who, picture, _ = self.asked("make the shadows darker and add a cross dissolve", RESOLVE, PLAN)
        self.assertEqual((who, picture), ("chatgpt", True))
        self.assertIn(self.asked("make the shadows darker and add a cross dissolve", RESOLVE, BASE)[0], brains.NEEDED)

    def test_a_small_task_that_keeps_failing_goes_up(self):
        self.assertEqual(self.asked("rename the note", CHROME, PLAN, ["tap 2: FAILED", "tap 3: CHANGED NOTHING"])[0], "chatgpt")

    def test_the_model_decides_what_is_only_talk(self):
        """No rule here sorts the sentences: every spoken one reaches the model, which may answer that nothing is to be done."""
        for said in ("we all went to the beach yesterday", "Okay, I like that.", "next clip", "ப்ளே பண்ணு"):
            self.assertIn(f'"{said}" came through the microphone', self.asked(said, {**CHROME, "heard": True}, BASE)[2], said)
        self.assertNotIn("came through the microphone", self.asked("next clip", CHROME, BASE)[2])

    def test_what_is_true_in_resolve_is_told_on_every_page(self):
        for screen, goal in ((SCREEN, "stop"), ("5 [check, on] ~Color Panel", "go back to the timeline"), (SCREEN, "make it warmer")):
            told = "\n".join(app_notes.of("resolve.exe", goal, screen))
            for fact in ("shift+4", "shift+6", "key k stops", '"action":"clip"'):
                self.assertIn(fact, told, goal)


class Big(unittest.TestCase):
    def test_which(self):
        for goal, state in (("put a title called Summer on the timeline", RESOLVE), ("in blender make a dragon with wings", CHROME), ("டாவின்சி ரிசால்வ்ல ஒரு டைட்டில் போடு", CHROME)):
            self.assertTrue(sp.big(goal, state), goal)
        for goal, state in (("next clip", RESOLVE), ("search youtube for blender tutorials", CHROME), ("open whatsapp and read the last message", CHROME), ("scroll down", RESOLVE)):
            self.assertFalse(sp.big(goal, state), goal)

class Keys(unittest.TestCase):
    def test_one_of_the_two_is_enough(self):
        for tiers, needs in (({}, ["gemini", "groq"]), ({"chatgpt": "paid"}, ["gemini", "groq"]), ({"gemini": "free"}, []), ({"groq": "free"}, []), (BASE, [])):
            with having(tiers), mock.patch.object(local, "_consent", lambda: True), mock.patch.object(local.screen_agent, "glide", lambda *a: ""):
                self.assertEqual(brains.missing(), needs)
                self.assertEqual(local.start_glide({}).get("error"), "key" if needs else None)
                self.assertEqual(bool(local.needs_keys()), bool(needs))
                self.assertEqual(local.status({})["needs"], ",".join(needs))

    def test_a_right_key_that_is_only_busy_is_kept(self):
        for provider, state in (("groq", "free"), ("gemini", "paid")):
            kept = []
            with having({}), mock.patch.object(keycheck, provider, lambda key: keycheck.KeyStatus(provider, "rate_limited")), \
                    mock.patch.object(local, "save", lambda **k: kept.append(k)), mock.patch.object(brains, "save_tiers", kept.append), mock.patch.object(brains, "warm"):
                r = local.check_key({"key": "x" * 30, "provider": provider, "save": True})
            self.assertTrue(r["ok"])
            self.assertEqual(kept[1], {provider: state})


class Listening(unittest.TestCase):
    def test_another_name_may_follow(self):
        self.assertFalse(hear.over("Close everything except Chrome.", 1.0, 1.0))
        self.assertTrue(hear.over("Close everything except Chrome.", 1.5, 1.0))
        self.assertTrue(hear.over("Chrome thavira ellam close pannu.", 0.5, 1.0))

    def hears(self, first, second=None, status=200):
        """(what brains.hear makes of Whisper's answers, the languages it was asked for)."""
        asked = []

        def answer(spec, wav, words="", only=""):
            asked.append(only)
            text, language, sure = second if only else first
            return mock.Mock(status_code=status, text="", json=lambda: {"text": text, "language": language, "segments": [{"avg_logprob": sure, "no_speech_prob": 0.02}]})
        with having({"groq": "free"}), mock.patch.object(brains, "_hear", answer):
            return brains.hear(b""), asked

    def test_only_english_and_tamil(self):
        self.assertEqual(self.hears(("Çelikler.", "Turkish", -0.4), ("Select.", "English", -0.5)), ("Select.", ["", "en"]))
        self.assertEqual(self.hears(("Select, La Play.", "French", -1.2), ("Select the clip.", "English", -0.2)), ("Select the clip.", ["", "en"]))
        self.assertEqual(self.hears(("Google லें இனிக்கி", "Tamil", -0.6), ("Chrome open பண்ணு. Chrome open பண்ணு.", "Tamil", -0.3)), ("Chrome open பண்ணு.", ["", "ta"]))
        self.assertEqual(self.hears(("क्रोम खोलो", "Hindi", -0.6), ("குரோம் ஓப்பன்", "Tamil", -0.4)), ("குரோம் ஓப்பன்", ["", "ta"]))

    def test_good_english_is_not_asked_again(self):
        self.assertEqual(self.hears(("Split the clip.", "English", -0.3)), ("Split the clip.", [""]))
        self.assertEqual(self.hears(("Select the clip.", "French", -0.17)), ("Select the clip.", [""]))

    def test_the_limit_is_not_about_credit(self):
        import viola_local
        text = ("429 Rate limit reached for model `whisper-large-v3` on requests per day (RPD): Limit 100, Used 100, Requested 1. Please try again in 14m24s. "
                "Need more tokens? Upgrade at https://console.groq.com/settings/billing")
        self.assertAlmostEqual(brains._pause("groq:x", text), 864)
        self.assertLess(brains._pause("groq:x", text.replace("14m24s", "3.7s").replace("requests per day (RPD)", "tokens per minute (TPM)")), 5)
        self.assertEqual(brains._pause("openai:x", "429 insufficient_quota"), 3600)
        with having({"groq": "free"}):
            self.assertIn("Groq's free limit is used up for today", viola_local.plain_error("groq: " + text))
            self.assertIn("OpenAI's account has no credit", viola_local.plain_error("openai: 429 insufficient_quota"))
        brains._cool.clear()

    def test_noise_is_nothing(self):
        for said, language, sure in (("Thank you.", "English", -0.3), ("Subtitles by the Amara.org community", "English", -0.3), (".", "English", -0.9), ("Split.", "Japanese", -1.02), ("Sleek,", "English", -1.5)):
            self.assertEqual(self.hears((said, language, sure), ("Split.", "English", -1.3))[0], "", said)

    def test_tamil_words(self):
        for said, app in (("குரோம் ஓபன் பண்ணு", "chrome"), ("நோட்பேட் ஓபன் பண்ணு", "notepad")):
            self.assertEqual((sp.instant(said) or [{}])[0].get("app"), app, said)


if __name__ == "__main__":
    unittest.main()
