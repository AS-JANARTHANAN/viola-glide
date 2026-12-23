""""New project" on the phone: the gallery opens, step by step, and only inside a video editor."""
import unittest

import testkit
import phone_quick as pq

HOME = {"pkg": "com.instagram.basel", "screen": "1 [button] New project\n2 [button] Settings"}
MENU = {"pkg": "com.instagram.basel", "screen": "1 [button] Camera\n2 [button] Gallery"}
GALLERY = {"pkg": "com.instagram.basel", "screen": "1 [button] Recents\n2 [button] Close"}


class Phone:
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def send(self, action, timeout=12):
        self.sent.append(action)
        return self.answers.pop(0) if self.answers else {}


class NewProject(unittest.TestCase):
    def test_to_the_gallery(self):
        phone = Phone(MENU, GALLERY)
        self.assertEqual(pq.run("create a new project", phone, HOME), pq.OPEN)
        self.assertEqual([a["n"] for a in phone.sent], [1, 2])

    def test_the_camera_when_he_says_so(self):
        phone = Phone(MENU, {})
        self.assertEqual(pq.run("new project with the camera", phone, HOME), "The camera is open.")
        self.assertEqual(phone.sent[-1]["n"], 1)

    def test_the_editor_is_opened_first(self):
        phone = Phone(HOME, MENU, GALLERY)
        self.assertEqual(pq.run("new project in Edits", phone, {"pkg": "com.whatsapp", "screen": ""}), pq.OPEN)
        self.assertEqual(phone.sent[0]["action"], "open_app")

    def test_elsewhere_a_model_decides(self):
        phone = Phone()
        self.assertIsNone(pq.run("create a new project", phone, {"pkg": "com.whatsapp", "screen": ""}))
        self.assertEqual(phone.sent, [])

    def test_already_there(self):
        self.assertEqual(pq.run("new project", Phone(), GALLERY), pq.OPEN)


if __name__ == "__main__":
    unittest.main()
