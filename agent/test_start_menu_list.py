"""The list of programs: read once, without removers, web pages and manuals, and kept when reading fails."""
import unittest
from unittest import mock

import testkit
import json
import os
import types

import installed_apps as apps

ROWS = [{"Name": " Paint ", "AppID": "paint"}, {"Name": "Uninstall Paint", "AppID": "u"}, {"Name": "Paint Website", "AppID": "w"}, {"Name": "Shop", "AppID": "http://x"},
        {"Name": "", "AppID": "none"}, {"Name": "Broken"}]


@unittest.skipUnless(os.name == "nt", "Windows only")
class Read(unittest.TestCase):
    def setUp(self):
        apps._apps, apps._at = [], 0.0

    def test_read_once_and_cleaned(self):
        run = mock.Mock(return_value=types.SimpleNamespace(stdout=json.dumps(ROWS).encode()))
        with mock.patch.object(apps.subprocess, "run", run):
            self.assertEqual(apps.refresh(), [("Paint", "paint")])
            apps.refresh()
        self.assertEqual(run.call_count, 1)

    def test_a_single_program(self):
        with mock.patch.object(apps.subprocess, "run", return_value=types.SimpleNamespace(stdout=json.dumps(ROWS[0]).encode())):
            self.assertEqual(apps.refresh(), [("Paint", "paint")])

    def test_the_old_list_stays_when_reading_fails(self):
        apps._apps = [("Paint", "paint")]
        with mock.patch.object(apps.subprocess, "run", side_effect=OSError("no")):
            self.assertEqual(apps.refresh(force=True), [("Paint", "paint")])


if __name__ == "__main__":
    unittest.main()
