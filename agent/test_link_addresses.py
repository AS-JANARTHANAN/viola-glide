"""Which addresses open: ordinary web pages do; links that hide where they go, or that start something, don't."""
import unittest

import testkit
import links


class Addresses(unittest.TestCase):
    def test_ordinary_ones(self):
        self.assertEqual(links.checked("https://example.com/a?b=1#c"), ("https://example.com/a?b=1#c", ""))
        self.assertEqual(links.checked("  example.com/page "), ("https://example.com/page", ""))
        self.assertEqual(links.checked("http://localhost:3000/")[1], "")

    def test_a_search_with_spaces(self):
        self.assertEqual(links.checked("https://example.com/s?q=black shoes")[0], "https://example.com/s?q=black%20shoes")

    def test_a_file_is_no_website(self):
        for name in ("setup.exe", "notes.txt", "script.py", "clip.mp4"):
            self.assertEqual(links.checked(name)[0], "", name)

    def test_other_kinds(self):
        for url in ("file:///c:/x", "javascript:alert(1)", "ms-settings:display", "data:text/html,x", "", None):
            self.assertEqual(links.checked(url)[0], "", url)

    def test_hidden_destinations(self):
        for url in ("https://bank.example@evil.example/", "https://bank%2eexample/", "https://a\u200bb.example/", "https://example.com/%E2%80%AEx",
                    "https://a..example/", "https://example.com:0/", "https://example.com:/", "https://example.com:99999/", "https://example.com/" + "a" * 5000):
            opened, why = links.checked(url)
            self.assertEqual(opened, "", url[:60])
            self.assertTrue(why.startswith("Refused"), url[:60])


if __name__ == "__main__":
    unittest.main()
