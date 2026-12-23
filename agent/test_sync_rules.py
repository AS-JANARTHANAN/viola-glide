"""What two devices may send each other: known kinds, an id on every message, and nothing that is not JSON."""
import unittest

import testkit
from sync import base


class Heard(base.NoSync):
    def _publish(self, kind, msg):
        if self._claim(msg["id"]):
            self._notify(kind, msg)


class Rules(unittest.TestCase):
    def test_messages(self):
        for kind, msg in (("mail", {"id": "1"}), ("cmd", {}), ("cmd", {"id": ""}), ("cmd", {"id": 5}), ("cmd", "text"), ("state", {"id": "1", "device": ""})):
            with self.assertRaises(ValueError):
                base.check_message(kind, msg)
        base.check_message("state", {"id": "1", "device": "pc"})

    def test_an_id_is_made(self):
        self.assertEqual(len(base.NoSync().send("cmd", {"a": 1})), 32)
        self.assertEqual(base.NoSync().send("cmd", {"id": "mine"}), "mine")

    def test_only_json(self):
        for bad in ({"a": float("nan")}, {"a": object()}):
            with self.assertRaises((ValueError, TypeError)):
                base.NoSync().send("cmd", bad)
        with self.assertRaises(TypeError):
            base.NoSync().send("cmd", ["list"])

    def test_the_same_id_once(self):
        link, got = Heard(), []
        link.listen("cmd", got.append)
        for _ in range(3):
            link.send("cmd", {"id": "x"})
        self.assertEqual(len(got), 1)

    def test_a_listener_gets_a_copy_and_may_fail(self):
        link, got = Heard(), []
        link.listen("cmd", lambda m: m["list"].append(1))
        link.listen("cmd", lambda m: 1 / 0)
        link.listen("cmd", got.append)
        with self.assertLogs("sync.base", "WARNING") as log:
            link.send("cmd", {"list": [], "text": "private words"})
        self.assertEqual(got[0]["list"], [])
        self.assertNotIn("private words", " ".join(log.output))

    def test_words_for_another_device_stay_unheard(self):
        link, got = Heard(), []
        link.listen("cmd", got.append)
        link.send("cmd", {"to_client": "other"})
        self.assertEqual(got, [])

    def test_closed_is_closed(self):
        link = Heard()
        link.close()
        for use in (lambda: link.send("cmd", {}), lambda: link.listen("cmd", print)):
            with self.assertRaises(RuntimeError):
                use()


if __name__ == "__main__":
    unittest.main()
