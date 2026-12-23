"""What a speech model wrote down: noise, its own favourite sentences and doubled phrases are nothing."""
import unittest

import testkit
import brains


def heard(text, language="english", **segment):
    return brains._written({"text": text, "language": language, "segments": [{"avg_logprob": -0.1, "no_speech_prob": 0.0, **segment}]})


class Written(unittest.TestCase):
    def test_words(self):
        self.assertEqual(heard(" Open   Edits. "), "Open Edits.")
        self.assertEqual(heard("Play it. Play it."), "Play it.")

    def test_noise(self):
        for text in ("Thank you.", "Thanks for watching!", "Subtitles by someone", "...", "you", "so so so"):
            self.assertEqual(heard(text), "", text)
        self.assertEqual(heard("Open it", avg_logprob=-0.9, no_speech_prob=0.8), "")

    def test_which_language_to_ask_again_in(self):
        for text, language, sure, again in (("Open it", "english", -0.1, ""), ("Open it", "german", -0.1, ""), ("Offnen", "german", -0.8, "en"),
                                            ("ஓபன் பண்ணு", "tamil", -0.1, "ta"), ("खोलो", "hindi", -0.1, "ta"), ("Öffne", "german", -0.1, "en")):
            brains.heard.update(language=language, sure=sure)
            self.assertEqual(brains._which(text), again, text)

    def test_times_beside_the_words(self):
        for text, words in (("00:00 open it", "open it"), ("[00:01] open it", "open it"), ("00:00 --> 00:02 open it", "open it"), ("00:00", ""), ("wake me at 10:30", "wake me at 10:30")):
            self.assertEqual(brains.spoken(text), words)


if __name__ == "__main__":
    unittest.main()
