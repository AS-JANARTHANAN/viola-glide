"""Speech is told from the noise of a room, also when it is quiet; a click of the mouse is not speech."""
import unittest

import testkit
import array

import hear


def piece(loud):
    return array.array("h", [loud, -loud] * (hear.STEP // 2)).tobytes()


class Speech(unittest.TestCase):
    def ear(self, *louds):
        ear = hear.Ear()
        for x in louds:
            ear.feed(piece(x))
        return ear

    def test_speech_and_a_click(self):
        self.assertTrue(self.ear(*[40] * 20, *[2000] * 6).talking)
        self.assertFalse(self.ear(*[40] * 20, *[2000] * 2, *[40] * 5).talking)
        self.assertFalse(self.ear(*[40] * 60).talking)

    def test_soft_speech_in_a_quiet_room(self):
        self.assertTrue(self.ear(*[20] * 20, *[160] * 6).talking)

    def test_a_loud_room_is_not_speech(self):
        ear = self.ear(*[900] * 60)
        ear.reset()
        for _ in range(20):
            ear.feed(piece(900))
        self.assertFalse(ear.talking)

    def test_a_little_before_the_first_word_is_kept(self):
        ear = self.ear(*[40] * 30, *[2000] * 6)
        self.assertEqual(len(ear.kept), 7 + 5)

    def test_the_quiet_at_the_end_is_cut(self):
        ear = self.ear(*[40] * 10, *[2000] * 10, *[40] * 20)
        self.assertAlmostEqual(ear.quiet, 1.0, places=3)
        self.assertLess(len(ear.sound()), len(b"".join(ear.kept)))


if __name__ == "__main__":
    unittest.main()
