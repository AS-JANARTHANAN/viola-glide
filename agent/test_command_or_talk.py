"""What is said in the room goes to Glide only when it is put like something to do."""
import unittest

import testkit
import hear


class Meant(unittest.TestCase):
    def test_commands(self):
        for said in ("open Chrome", "please make it warmer", "could you add a title", "I like this. Can you put it on every clip?", "play pannu", "undo that", "brightness konjam increase pannu",
                     "இதை ப்ளே பண்ணு"):
            self.assertTrue(hear.meant(said), said)

    def test_talk(self):
        for said in ("I think it looks nice", "we were there yesterday", "that is a good song", "hello how are you", ""):
            self.assertFalse(hear.meant(said), said)


if __name__ == "__main__":
    unittest.main()
