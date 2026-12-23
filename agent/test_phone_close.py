""""Close Edits" closes the app; "close the panel" is something inside it and goes to a model."""
import unittest

import testkit
import phone_quick as pq
from test_phone_new_project import Phone

EDITS = {"pkg": "com.instagram.basel", "app": "Edits", "screen": "1 [button] Play"}


class Close(unittest.TestCase):
    def test_one_app(self):
        phone = Phone({"state": "running"})
        self.assertEqual(pq.run("close Spotify", phone, EDITS), "Spotify is closed.")
        self.assertEqual((phone.sent[0]["action"], phone.sent[0]["app"].lower()), ("close_app", "spotify"))

    def test_the_answers_of_the_phone(self):
        for error, want in (("NOT OPEN", "Spotify isn't open."), ("busy", "I couldn't close Spotify: busy"), ("NO SUCH APP", None)):
            self.assertEqual(pq.run("close Spotify", Phone({"error": error}), EDITS), want)
        self.assertEqual(pq.run("close Spotify", Phone(None), EDITS), "The phone didn't answer.")

    def test_something_inside_the_app(self):
        for said in ("close the panel", "close this project", "close it", "close the keyboard"):
            phone = Phone()
            self.assertIsNone(pq.run(said, phone, EDITS), said)
            self.assertEqual(phone.sent, [], said)

    def test_all_the_others(self):
        phone = Phone({"state": "running"}, {})
        self.assertEqual(pq.run("close all the other apps", phone, EDITS), "Closed the other apps. Edits stayed.")
        self.assertEqual((phone.sent[0]["action"], phone.sent[0]["keep"]), ("close_apps", "Edits"))

    def test_which_app_stays_must_be_known(self):
        phone = Phone()
        self.assertIn("Which app should stay open", pq.run("close all the other apps", phone, {"pkg": "x", "screen": ""}))
        self.assertEqual(phone.sent, [])


if __name__ == "__main__":
    unittest.main()
