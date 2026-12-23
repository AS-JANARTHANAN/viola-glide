"""Opening a link: only web addresses, never a file or a program."""
import unittest
from unittest import mock

import testkit
import assistant_tools
import devices
import tools


class LinksOnly(unittest.TestCase):
    def test_only_web_addresses_are_opened_here(self):
        with mock.patch.object(tools.webbrowser, "open") as opened, mock.patch.object(tools, "ON_LAPTOP", True):
            for bad in ("file:///C:/x.txt", "C:\\x.txt", "javascript:alert(1)", "notes", ""):
                self.assertEqual(tools.open_on_laptop(bad), "Only web links can be opened.", bad)
            opened.assert_not_called()
            self.assertIn("Opened", tools.open_on_laptop("https://example.com/a"))
            opened.assert_called_once_with("https://example.com/a")

    def test_from_a_server_the_laptop_opens_it(self):
        with mock.patch.object(tools, "ON_LAPTOP", False), mock.patch.object(devices, "run_on_laptop", return_value={"ok": True}) as run:
            tools.open_on_laptop("https://example.com")
        run.assert_called_once_with("open_url", {"url": "https://example.com"}, timeout=30)

    def test_the_laptop_side_refuses_files_too(self):
        with mock.patch.object(devices, "run_on_laptop") as run:
            self.assertEqual(assistant_tools.open_on_laptop("file:///etc/hosts"), "Only web links can be opened.")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
