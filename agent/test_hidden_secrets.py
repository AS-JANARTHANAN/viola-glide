"""Secrets never reach the log, the screen or a model, and the rest of a message stays readable. All keys here are made up."""
import unittest
from unittest import mock

import testkit
import os

import redact

FAKE = "x1Y2" * 9


class Hidden(unittest.TestCase):
    def gone(self, text, secret=FAKE):
        got = redact.clean(text)
        self.assertNotIn(secret, got, text[:40])
        self.assertIn(redact.HIDDEN, got)
        return got

    def test_keys_of_many_services(self):
        for head in ("sk-", "AIza", "gsk_", "ghp_", "xoxb-", "xapp-", "hf_", "vck_", "ya29.", "glpat-"):
            self.assertEqual(self.gone(f"401 for {head}{FAKE}, try again"), "401 for [hidden], try again")

    def test_every_way_to_sign_in(self):
        for line in (f"Authorization: Bearer {FAKE}", f"Authorization: Token {FAKE}", f"authorization: Digest user=a, response={FAKE}", f'"Authorization": "{FAKE}"', f"x-api-key: {FAKE}"):
            self.gone(line)

    def test_signed_links(self):
        for name in ("sig", "signature", "X-Amz-Signature", "X-Goog-Credential", "access_token", "key"):
            self.assertTrue(self.gone(f"GET https://a.example/f?{name}={FAKE}&n=1").endswith("&n=1"), name)

    def test_a_password_with_odd_signs_in_a_link(self):
        self.assertEqual(redact.clean("https://me:hun/ter@22@proxy.example:80/x"), "https://[hidden]@proxy.example:80/x")

    def test_the_number_of_an_account(self):
        got = self.gone("429 limit reached for model `m` in organization `org_01abcdefghij2klmnop` on requests per day", "org_01abcdefghij2klmnop")
        self.assertIn("requests per day", got)

    def test_its_own_keys_whatever_they_look_like(self):
        with mock.patch.dict(os.environ, A_API_KEY="plainwords-one", B_TOKEN="plainwords-one-longer", C_KEY="short"):
            self.assertEqual(redact.clean("sent plainwords-one-longer, plainwords-one, short"), "sent [hidden], [hidden], short")


if __name__ == "__main__":
    unittest.main()
