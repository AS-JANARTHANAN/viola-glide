"""The last eight pictures are kept and no more; an answer finds the one it was given for."""
import unittest
from unittest import mock

import testkit
import screen_eye as eye


class Pictures(unittest.TestCase):
    def setUp(self):
        self.ring = eye.Ring(3)

    def push(self):
        return self.ring.push(eye.Frame(self.ring.next_id(), 0.0, 1, (100, 50, 900, 650), 0.5))

    def test_found_by_number(self):
        frames = [self.push() for _ in range(5)]
        self.assertIsNone(self.ring.get(frames[0].fid))
        self.assertIs(self.ring.get(frames[3].fid), frames[3])
        self.assertIs(self.ring.newest(), frames[4])

    def test_a_point_in_the_picture_on_the_desktop(self):
        self.assertEqual(self.push().to_desktop(100, 50), (300, 150))

    def test_what_happened_meanwhile(self):
        with mock.patch.object(eye.time, "time", side_effect=[10.0, 20.0, 30.0]):
            self.ring.note("opened Chrome")
            self.ring.note("opened Chrome")
            self.ring.note("opened Paint")
        self.assertEqual(len(self.ring.events), 2)
        self.assertEqual([x.split(" ", 1)[1] for x in self.ring.since(15.0)], ["opened Paint"])


if __name__ == "__main__":
    unittest.main()
