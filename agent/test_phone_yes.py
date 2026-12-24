"""Nothing final is pressed on the phone without a pressed yes: Send, Delete, Post, Install and orders, with a pretend phone. Offline."""
import threading
import time
import unittest
from unittest import mock

import testkit  # noqa: F401
import viola_local as v
import phone_link
import risk
import screen_agent as sa

CHAT = "1 [text] Asha\n2 [field] See you at 6\n3 [button] {}\n4 [button] Attach"


class Pretend(sa._Phone):
    """A phone with the app's own rule: a final button is refused with a question and a number, which counts once, on the same screen."""

    def __init__(self, screen: str, new: bool = True, pkg: str = "org.example.app") -> None:
        self.where, self.path, self.changed, self.session = "phone", None, threading.Event(), "s"
        self.screen, self.new, self.pkg, self.sent, self.pressed = screen, new, pkg, [], []
        self.open, self.count, self.shown, self.on_ask, self.seq = None, 0, [], None, 0
        self.latest = self.state()

    def state(self, **more) -> dict:
        return {"state": "running", "pkg": self.pkg, "screen": self.screen, "error": None, "user_seq": self.seq,
                **({"asks": 1, "asking": bool(self.open)} if self.new else {}), **more}

    def _send(self, action: dict, timeout: float) -> dict:
        self.sent.append(action)
        extra = {}
        if action["action"] == "tap":
            name = sa._label(self.screen, action.get("n")).split("] ", 1)[-1] or str(action.get("label") or "")
            place = (name, self.screen)
            if self.new and (risk.final(name) or action.get("confirm")):
                if action.get("approved"):
                    good, self.open = self.open == (action["approved"], place), None
                    if not good:
                        extra = {"error": "Refused: the screen changed"}
                else:
                    self.count += 1
                    self.open = (f"q{self.count}", place)
                    extra = {"error": "Refused: too old", "needs_yes": {"id": f"q{self.count}", "label": name, "kind": "action", "text": f"Shall I press {name}?"}}
            if not extra:
                self.pressed.append(name)
        elif action.get("shot"):
            extra = {"shot": "AAAA"}
        elif action.get("ask"):
            self.shown.append(action["ask"])
            if self.on_ask:
                self.on_ask(action["ask"])
        self.latest = self.state(**extra)
        return self.latest


class Case(unittest.TestCase):
    def setUp(self):
        for what, value in (("APPROVAL_WAIT", 0.6), ("KEEPALIVE", 0.3), ("_board", lambda: None), ("_tell", lambda *a: self.told.append(a[1])),
                            ("_progress", lambda *a: None), ("_front_gate", lambda *a: ""), ("_live", None)):
            p = mock.patch.object(sa, what, value)
            p.start()
            self.addCleanup(p.stop)
        self.told = []
        self.addCleanup(sa._now.update, {"phone": None, "laptop": None})

    def go(self, phone: Pretend, *steps: dict, goal: str = "do what is needed in this app") -> str:
        """Run a task whose model answers with these steps."""
        left = [dict(s) for s in steps]
        job = sa.Job(rank=(0, 0), goal=goal)
        sa._now["phone"] = job
        with mock.patch.object(sa, "_ask_model", lambda *a, **k: left.pop(0) if left else {"action": "done", "summary": "All done."}):
            return sa._steps(job, phone, dict(phone.latest))


class Asks(Case):
    def test_no_answer_no_press(self):
        for name in ("Send", "Delete", "Post", "Install", "நீக்கு"):
            phone = Pretend(CHAT.format(name))
            said = self.go(phone, {"action": "tap", "n": 3})
            self.assertEqual(phone.pressed, [], name)
            self.assertIn("nobody answered", said)
            self.assertTrue(phone.shown, "the question stood on the phone")
            self.assertNotIn("ask", phone.sent[-1])

    def test_no_means_no(self):
        for name in ("Send", "Delete", "Post", "Install"):
            phone = Pretend(CHAT.format(name))
            phone.on_ask = lambda q: sa.phone_pressed(q, False)
            self.assertIn("you said no", self.go(phone, {"action": "tap", "n": 3}))
            self.assertEqual(phone.pressed, [])

    def test_yes_presses_once(self):
        for name in ("Send", "Delete", "Post", "Install"):
            phone = Pretend(CHAT.format(name))
            phone.on_ask = lambda q: sa.phone_pressed(q, True)
            self.assertEqual(self.go(phone, {"action": "tap", "n": 3}), "All done.")
            self.assertEqual(phone.pressed, [name])
            self.assertEqual([c.get("approved") for c in phone.sent if c["action"] == "tap"], [None, "q1"])

    def test_a_second_press_asks_again(self):
        phone, asked = Pretend(CHAT.format("Send")), []
        phone.on_ask = lambda q: (asked.append(q), sa.phone_pressed(q, len(set(asked)) == 1))
        self.assertIn("you said no", self.go(phone, {"action": "tap", "n": 3}, {"action": "tap", "n": 3, "think": "again"}))
        self.assertEqual((phone.pressed, sorted(set(asked))), (["Send"], ["q1", "q2"]))

    def test_the_users_own_command_is_no_yes(self):
        phone = Pretend(CHAT.format("Send"))
        self.assertIn("Not done", self.go(phone, {"action": "tap", "n": 3}, goal="tap Send"))
        self.assertEqual(phone.pressed, [])

    def test_by_position_and_with_confirm(self):
        phone = Pretend("1 [text] A drawing")
        self.assertIn("Not done", self.go(phone, {"action": "tap", "x": 900, "y": 900, "label": "Send"}))
        order = Pretend("1 [text] Total 499\n2 [button] Proceed")
        self.assertIn("Not done", self.go(order, {"action": "confirm_order", "n": 2, "summary": "a shirt"}))
        self.assertEqual((phone.pressed, order.pressed), ([], []))

    def test_harmless_buttons_do_not_ask(self):
        for name in ("Posts", "Install guide", "Sender", "Next", "Undo", "New post"):
            phone = Pretend(CHAT.format(name))
            self.assertEqual(self.go(phone, {"action": "tap", "n": 3}), "All done.")
            self.assertEqual((phone.pressed, phone.shown), ([name], []))


class Moves(Case):
    def test_the_numbers_moved_meanwhile(self):
        phone = Pretend(CHAT.format("Send"))
        with mock.patch.object(phone, "state", lambda **m: Pretend.state(phone, **m)):
            self.assertEqual(sa._same_step({"action": "tap", "n": 3}, phone.screen, "1 [text] New\n" + "2 [text] Asha\n3 [button] Attach\n4 [button] Send"), {"action": "tap", "n": 4})
        self.assertIsNone(sa._same_step({"action": "tap", "n": 3}, phone.screen, "1 [button] Home"))
        self.assertIsNone(sa._same_step({"action": "tap", "n": 3}, phone.screen, "1 [button] Send\n2 [button] Send"))

    def test_another_screen_after_the_yes(self):
        phone = Pretend(CHAT.format("Delete"))

        def yes(q):
            sa.phone_pressed(q, True)
            phone.screen = "1 [text] Photos\n2 [button] Share"
        phone.on_ask = yes
        self.go(phone, {"action": "tap", "n": 3})
        self.assertEqual(phone.pressed, [])

    def test_another_message_after_the_yes(self):
        phone = Pretend(CHAT.format("Send"))

        def yes(q):
            sa.phone_pressed(q, True)
            phone.screen = phone.screen.replace("See you at 6", "I quit")
        phone.on_ask = yes
        self.go(phone, {"action": "tap", "n": 3})
        self.assertEqual(phone.pressed, [])

    def test_the_user_used_the_phone_instead(self):
        phone = Pretend(CHAT.format("Send"))
        phone.on_ask = lambda q: setattr(phone, "seq", phone.seq + 1)
        self.assertIn("screen changed", self.go(phone, {"action": "tap", "n": 3}))
        self.assertEqual(phone.pressed, [])

    def test_stop_while_it_asks(self):
        phone = Pretend(CHAT.format("Send"))
        phone.on_ask = lambda q: sa.stop_phone_screen()
        self.assertEqual(self.go(phone, {"action": "tap", "n": 3}), "Stopped as asked.")
        self.assertEqual(phone.pressed, [])


class Words(Case):
    """Only a press is a yes."""

    def during(self, act) -> tuple[list, list, str]:
        phone, got = Pretend(CHAT.format("Send")), []
        phone.on_ask = lambda q: got or got.append(act(q))
        return phone.pressed, got, self.go(phone, {"action": "tap", "n": 3})

    def test_a_spoken_yes(self):
        for word in ("yes", "Yes, send it", "seri", "ok"):
            pressed, got, said = self.during(lambda q, w=word: sa.phone_asks(w, True))
            self.assertIn("press Yes or No", got[0])
            self.assertEqual(pressed, [])
            self.assertIn("nobody answered", said)

    def test_a_typed_yes(self):
        pressed, got, _ = self.during(lambda q: phone_link._on_phone(v, {"goal": "yes"}))
        self.assertIn("Please press", got[0]["text"])
        self.assertEqual(pressed, [])

    def test_a_spoken_no(self):
        pressed, got, said = self.during(lambda q: sa.phone_asks("No, stop", True))
        self.assertEqual(got, ["I didn't press it."])
        self.assertIn("you said no", said)
        self.assertEqual(pressed, [])

    def test_a_wrong_or_old_number(self):
        for wrong in ("", "q0", "q11"):
            pressed, got, said = self.during(lambda q, w=wrong: phone_link.PHONE_OPS["answer"](v, {"id": w, "yes": True}))
            self.assertIn("over", got[0]["error"])
            self.assertEqual(pressed, [])

    def test_only_true_is_yes(self):
        pressed, got, said = self.during(lambda q: phone_link.PHONE_OPS["answer"](v, {"id": q, "yes": "true"}))
        self.assertIn("you said no", said)

    def test_the_card_on_the_phone(self):
        pressed, got, said = self.during(lambda q: phone_link.PHONE_OPS["answer"](v, {"id": q, "yes": True}))
        self.assertEqual((pressed, got, said), (["Send"], [{}], "All done."))
        self.assertEqual(phone_link.PHONE_OPS["answer"](v, {"id": "q1", "yes": True}).get("error", "")[:8], "That que")

    def test_a_yes_from_a_call(self):
        pressed, got, said = self.during(lambda q: [sa._relayed(sa._now["phone"], {"approval": True})])
        self.assertEqual(pressed, [])
        self.assertIn("nobody answered", said)

    def test_the_other_way_to_answer_is_shut(self):
        pressed, got, _ = self.during(lambda q: sa.approve_screen_order(True))
        self.assertIn("press on Yes", got[0])
        self.assertEqual(pressed, [])


class BothWait(Case):
    def test_each_answer_goes_to_its_own_question(self):
        class Link:
            sent = []

            def send(self, m):
                self.sent.append(m)
        pc = sa.Job(rank=(0, 1), goal="x", device="laptop")
        pc.waiting_order, pc.waiting_kind, pc.ask_id = "send it", "action", "job-1"
        sa._now["laptop"] = pc
        with mock.patch.object(sa, "LINK", Link()), mock.patch.object(sa.wa_tools, "laptop_free", lambda: True):
            phone, got = Pretend(CHAT.format("Send")), []

            def press(q):
                sa._bar_answer({"id": q, "yes": True})
                got.append((pc.approval, pc.approved.is_set()))
            phone.on_ask = press
            self.go(phone, {"action": "tap", "n": 3})
            self.assertEqual((phone.pressed, got), (["Send"], [(None, False)]))
            sa._bar_answer({"id": "job-1", "yes": True})
            self.assertTrue(pc.approval)

    def test_the_bar_on_the_pc_shows_it_too(self):
        sent = []
        live = mock.Mock(lap=mock.Mock(session="pc"))
        with mock.patch.object(sa, "_live", live), mock.patch.object(sa, "LINK", mock.Mock(send=sent.append)):
            phone = Pretend(CHAT.format("Send"))
            phone.on_ask = lambda q: sa._bar_answer({"id": q, "yes": True})
            self.go(phone, {"action": "tap", "n": 3})
        self.assertEqual([(m["t"], m["id"], m.get("device")) for m in sent], [("ask", "q1", "phone"), ("unask", "q1", None)])
        self.assertEqual(phone.pressed, ["Send"])


class OldApp(Case):
    def test_an_old_phone_app_presses_nothing_final(self):
        for name in ("Send", "Delete", "Post", "Install", "(icon at 900 900)"):
            phone = Pretend(CHAT.format(name), new=False)
            said = self.go(phone, {"action": "tap", "n": 3})
            self.assertIn("too old to ask", said)
            self.assertEqual([c for c in phone.sent if c["action"] == "tap"], [])

    def test_the_rest_still_works(self):
        phone = Pretend(CHAT.format("Next"), new=False)
        self.assertEqual(self.go(phone, {"action": "tap", "n": 3}), "All done.")
        self.assertEqual(phone.pressed, ["Next"])

    def test_quick_commands_go_the_same_way(self):
        phone = Pretend("1 [button] New project\n2 [button] Delete", new=False, pkg="com.instagram.basel")
        with mock.patch.object(sa.phone_quick, "run", lambda goal, phone, state: phone.send({"action": "tap", "n": 2})):
            self.assertIn("too old to ask", self.go(phone, goal="new project"))
        self.assertEqual(phone.sent, [])


if __name__ == "__main__":
    unittest.main()
