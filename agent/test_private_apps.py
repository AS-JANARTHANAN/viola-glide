"""Which apps count as private: chats, mail and pictures do, a browser or an editor does not."""
import unittest

import testkit
import wa_tools as wa


class Private(unittest.TestCase):
    def test_what_is_asked_for(self):
        for text in ("open WhatsApp", "open insta", "my gallery", "read my mails", "https://wa.me/1", "the hidden folder", "வாட்ஸ்அப் open"):
            self.assertTrue(wa.PRIVATE.search(text), text)
        for text in ("open YouTube", "open Maps", "play music", "open the calculator", "instant noodles", "a signal"):
            self.assertFalse(wa.PRIVATE.search(text), text)

    def test_what_is_in_front(self):
        for app in ("com.whatsapp", "com.google.android.apps.messaging", "Inbox - Outlook", "org.telegram.messenger"):
            self.assertTrue(wa.PRIVATE_APPS.search(app), app)
        for app in ("com.android.chrome", "Calculator", "DaVinci Resolve"):
            self.assertFalse(wa.PRIVATE_APPS.search(app), app)


if __name__ == "__main__":
    unittest.main()
