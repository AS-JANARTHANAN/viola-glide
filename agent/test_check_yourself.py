""""Check yourself": what is missing, the worst first, each with what to do about it."""
import unittest

import testkit
import doctor

FINE = {"keys": True, "consent": True, "engine": True, "writable": True, "free": doctor.ROOM, "listen": True, "mic": True, "hears": True}


class Check(unittest.TestCase):
    def test_all_is_well(self):
        self.assertEqual(doctor.problems(FINE), [])
        self.assertIn("Everything Glide needs is there", doctor.answer(FINE))
        self.assertIn("phone is connected", doctor.answer({**FINE, "phone": {"paired": True, "on": True, "control": True}}))

    def test_each_problem(self):
        for change, words in (({"keys": False}, "no working AI key"), ({"wait": 40}, "40 seconds"), ({"wait": 600}, "10 minutes"), ({"consent": False}, "may not use this screen"),
                              ({"engine": False}, "viola.exe"), ({"writable": False}, "can't write"), ({"free": 1 << 20}, "1 MB are left"), ({"listen": False}, "Listening is switched off"),
                              ({"mic": False}, "microphone"), ({"hears": False}, "write down your voice"), ({"phone": {"paired": True, "name": "Pixel"}}, "Pixel isn't connected"),
                              ({"phone": {"on": True, "control": False}}, "Screen control is off")):
            bad = doctor.problems({**FINE, **change})
            self.assertEqual(len(bad), 1, change)
            self.assertIn(words, bad[0])

    def test_several(self):
        said = doctor.answer({**FINE, "keys": False, "listen": False})
        self.assertTrue(said.startswith("2 things need you: 1. There is no working AI key"))

    def test_what_asks_for_it(self):
        for said in ("check yourself", "Viola, is everything ok?", "why can't you hear me", "run a self-test"):
            self.assertTrue(doctor.asked(said.replace(",", "")), said)
        for said in ("check my mail", "test the microphone app", ""):
            self.assertFalse(doctor.asked(said), said)


if __name__ == "__main__":
    unittest.main()
