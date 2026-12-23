""""Open Chrome and ..." is started before the sentence is over."""
import unittest
from unittest import mock

import testkit
import installed_apps
import screen_plan as sp


@mock.patch.object(installed_apps, "find", lambda name: None)
class Start(unittest.TestCase):
    def test_the_part_that_is_sure(self):
        for said, part in (("open chrome and look for shoes", "open chrome"), ("open youtube then play music", "open youtube"), ("க்ரோம் ஓபன் பண்ணி மெயில் பாரு", "chrome open pannu")):
            self.assertEqual(sp.first_part(said), part, said)

    def test_nothing_before_it_is_sure(self):
        for said in ("open chrome", "scroll down and stop", "open the file and read it", "and open chrome", ""):
            self.assertEqual(sp.first_part(said), "", said)


if __name__ == "__main__":
    unittest.main()
