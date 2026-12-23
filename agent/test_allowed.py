""""For this chat" and "always": what can be remembered, for how long, and that sending or deleting is asked every time."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import viola_local  # noqa: F401  (first: it chooses the local store)
import allowed
import paths
import screen_agent as sa
import wa_tools


class Kept(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for target, name, value in ((paths, "DATA", Path(self.dir.name)), (allowed, "_chats", {})):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_once_this_chat_always(self):
        key = allowed.work_in("Terminal")
        allowed.keep(key, "", "a")
        self.assertFalse(allowed.has(key, "a"))
        allowed.keep(key, "chat", "a")
        self.assertTrue(allowed.has(key, "a"))
        self.assertFalse(allowed.has(key, "b"))
        allowed.keep(key, "always", "a")
        self.assertTrue(allowed.has(key, "b"))
        self.assertEqual(allowed.forget(key), [])
        self.assertFalse(allowed.has(key, "a") or allowed.has(key, "b"))

    def test_only_harmless_buttons(self):
        self.assertEqual(allowed.press("Export", "export the film", "Resolve.exe"), "press export in resolve")
        self.assertEqual(allowed.press("Save", "save it", "chrome.exe", "https://www.canva.com/design/1"), "press save in chrome on canva.com")
        for label, why in (("Send", "send the mail"), ("Delete", "delete the clip"), ("Save", "replaces the old file and deletes it"), ("Pay now", ""), ("Buy", ""), ("Post", ""),
                           ("Install", ""), ("Submit", ""), ("OK", "send it"), ("Accept", ""), ("Save", "save the new password")):
            self.assertEqual(allowed.press(label, why, "chrome.exe"), "", label)
        self.assertEqual(allowed.work_in("all"), "")

    def test_one_program_has_one_key(self):
        self.assertEqual(len({allowed.work_in(x) for x in ("vscode", "VS Code", "Visual Studio Code", "Code.exe")}), 1)

    def test_a_broken_file_allows_nothing(self):
        paths.data(allowed.FILE).write_text('{"x": 1', encoding="utf-8")
        self.assertEqual(allowed.always(), [])

    def ask(self, job, allow, answer):
        """One question; answer = what the bubble sends back, or None when nobody should be asked."""
        sent = []

        class Link:
            def send(self, m):
                sent.append(m)
                if m["t"] == "ask" and answer:
                    threading.Timer(0.05, lambda: sa._bar_answer({"id": m["id"], **answer})).start()
                return True

        lap = mock.Mock(session="s")
        with mock.patch.object(sa, "LINK", Link()), mock.patch.object(wa_tools, "laptop_free", lambda: True), mock.patch.object(sa, "_board", lambda: None), \
                mock.patch.object(sa, "_tell", lambda *a: None), mock.patch.object(sa, "APPROVAL_WAIT", 2), mock.patch.dict(sa._now, {"laptop": job}):
            got = sa._answer(job, lap, "action", "unlock terminal", "Unlock terminal", "?", allow=allow)
        return got, [m for m in sent if m["t"] == "ask"]

    def job(self, thread="t1"):
        return sa.Job(rank=(0, 1), goal="x", device="laptop", thread=thread)

    def test_asked_once_then_not_again(self):
        key = allowed.work_in("terminal")
        got, asked = self.ask(self.job(), key, {"yes": True, "scope": "chat"})
        self.assertTrue(got and asked[0]["more"])
        self.assertEqual(self.ask(self.job(), key, None), (True, []))
        got, asked = self.ask(self.job("t2"), key, {"yes": True})
        self.assertTrue(got and asked)  # another chat asks; a plain yes counts once
        got, asked = self.ask(self.job("t2"), key, {"yes": True, "scope": "always"})
        self.assertTrue(got and asked)
        self.assertEqual(self.ask(self.job("t3"), key, None), (True, []))

    def test_no_is_never_remembered_and_risky_ones_offer_only_yes(self):
        key = allowed.work_in("terminal")
        self.assertIs(self.ask(self.job(), key, {"yes": False, "scope": "always"})[0], False)
        self.assertEqual(allowed.always(), [])
        got, asked = self.ask(self.job(), "", {"yes": True, "scope": "always"})
        self.assertTrue(got)
        self.assertNotIn("more", asked[0])
        self.assertEqual(allowed.always(), [])

    def test_typed_answers(self):
        for said, always in (("always", True), ("always allow", True), ("yes, always", True), ("எப்போதும்", True), ("for this chat", False), ("yes for this chat", False), ("on this chat always yes", False),
                             ("இந்த சாட்டுக்கு", False)):
            m = sa._YES_MORE.match(said)
            self.assertTrue(m, said)
            self.assertEqual(bool(m[1]), always, said)
        for said in ("yes", "always use dark mode", "no", "this chat is nice"):
            self.assertIsNone(sa._YES_MORE.match(said), said)

    def test_only_locked_programs_are_asked_about(self):
        self.assertFalse(sa._locked("blender"))
        self.assertTrue(sa._locked("terminal"))


if __name__ == "__main__":
    unittest.main()
