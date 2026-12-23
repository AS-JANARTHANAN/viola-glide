"""A quiet recording is made louder before it is written down; a loud one stays as it is."""
import unittest

import testkit
import array
import io
import wave

import hear


class Level(unittest.TestCase):
    def test_louder(self):
        soft = array.array("h", [300, -300] * 4000).tobytes()
        self.assertAlmostEqual(hear.loudness(hear.louder(soft)), 6000, delta=10)
        loud = array.array("h", [20000, -20000] * 4000).tobytes()
        self.assertEqual(hear.louder(loud), loud)
        self.assertEqual(hear.louder(b""), b"")

    def test_a_click_does_not_keep_it_quiet(self):
        a = array.array("h", [1500, -1500] * 7000)
        a[0] = 32000
        self.assertGreater(hear.loudness(hear.louder(a.tobytes())), 10000)

    def test_never_too_loud_for_its_format(self):
        a = array.array("h", [1000, -1000] * 7000)
        a[7] = 32767
        self.assertLessEqual(max(array.array("h", hear.louder(a.tobytes()))), 32767)

    def test_a_proper_wav_file(self):
        with wave.open(io.BytesIO(hear.as_wav(b"\0\0" * 1600))) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()), (1, 2, 16000, 1600))


if __name__ == "__main__":
    unittest.main()
