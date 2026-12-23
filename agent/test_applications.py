"""Job applications: tracked with their date, listed, and hidden once removed."""
import unittest
from unittest import mock

import testkit
from datetime import datetime

import tools


@mock.patch.object(tools, "now", lambda: datetime(2026, 3, 10, 9, 0, tzinfo=tools.IST))
class Applications(unittest.TestCase):
    def setUp(self):
        testkit.wipe("applications")

    def test_tracked_and_listed(self):
        self.assertEqual(tools.add_application("Acme", "Tester"), "Tracking the application to Acme for Tester.")
        tools.add_application("Globex")
        listed = tools.list_applications()
        self.assertIn("Acme (Tester, applied 2026-03-10)", listed)
        self.assertIn("Globex (role not given", listed)

    def test_none(self):
        self.assertEqual(tools.list_applications(), "No applications tracked.")

    def test_removed_ones_are_hidden(self):
        tools.add_application("Acme")
        testkit.account().collection("applications").get()[0].reference.update({"removed": True})
        self.assertEqual(tools.applications_all(), [])


if __name__ == "__main__":
    unittest.main()
