"""Browser history and accounts: read from the laptop, and a clear answer when a name fits two accounts."""
import unittest
from unittest import mock

import testkit
import assistant_tools as at
import devices


def laptop(**answer):
    return mock.patch.object(devices, "run_on_laptop", return_value=answer)


class Browser(unittest.TestCase):
    ITEM = {"at": "Mon", "account": "Home", "title": "cheap flights", "url": "https://example.com/q"}

    def test_a_search_shows_words_not_the_address(self):
        with laptop(ok=True, items=[self.ITEM]):
            self.assertNotIn("https", at.browser_history(site="google"))
            self.assertIn("https", at.browser_history(site="youtube"))

    def test_nothing_found(self):
        with laptop(ok=True, items=[]):
            self.assertIn("Nothing about 'cats' in his browser history for the last 3 days", at.browser_history(query="cats", days=3))

    def test_accounts(self):
        with laptop(ok=True, profiles=[{"name": "Home", "email": "", "browser": "Edge"}]):
            self.assertEqual(at.browser_accounts(), "Home (not signed in, Edge)")

    def test_open_in_an_account(self):
        with laptop(ok=True, profile="Work", email="w@example.com", browser="Chrome"):
            self.assertIn("in the Work profile", at.open_in_account("https://example.com", "work"))
        with laptop(ok=False, error="AMBIGUOUS: two profiles match"):
            self.assertEqual(at.open_in_account("https://example.com", "w"), "AMBIGUOUS: two profiles match")
        with laptop(ok=False, offline=True, error="asleep"):
            self.assertTrue(at.open_in_account("https://example.com", "w").startswith(at.LAPTOP_DOWN))


if __name__ == "__main__":
    unittest.main()
