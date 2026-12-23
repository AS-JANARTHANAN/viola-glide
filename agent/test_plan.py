"""Signing in with a ChatGPT plan, against a pretend OpenAI: nothing leaves this PC."""
import base64
import json
import os
import tempfile
import threading
import time
import types
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

os.environ.setdefault("VIOLA_STORE", "local")
os.environ.setdefault("VIOLA_LOCAL", "1")

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

import brains
import chatgpt_plan as plan

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
b64 = plan._b64


def signed(claims: dict) -> str:
    head = b64(json.dumps({"alg": "RS256", "kid": "k1"}).encode()) + "." + b64(json.dumps(claims).encode())
    return head + "." + b64(KEY.sign(head.encode(), padding.PKCS1v15(), hashes.SHA256()))


class OpenAI:
    """Just enough of auth.openai.com."""

    def __init__(self, scopes=plan.SCOPE, **claims):
        self.scopes, self.claims, self.asked, self.nonce, self.refreshes, self.dead = scopes, claims, [], "", 0, False

    def get(self, url, **k):
        n = KEY.public_key().public_numbers()
        size = lambda x: b64(x.to_bytes((x.bit_length() + 7) // 8, "big"))  # noqa: E731
        data = {"jwks_uri": plan.AUTH + "/keys", "revocation_endpoint": plan.AUTH + "/revoke"} if "well-known" in url else \
            {"keys": [{"kid": "k1", "kty": "RSA", "n": size(n.n), "e": size(n.e)}]}
        return types.SimpleNamespace(status_code=200, json=lambda: data)

    def post(self, url, data, **k):
        self.asked.append((url, data))
        if data.get("grant_type") == "refresh_token":
            self.refreshes += 1
            if self.dead:
                return types.SimpleNamespace(status_code=400, json=lambda: {"error": "refresh_token_reused"})
            return self._ok({"access_token": f"new{self.refreshes}", "refresh_token": f"r{self.refreshes}", "expires_in": 3600})
        if "revoke" in url:
            return self._ok({})
        claims = {"iss": plan.AUTH, "aud": "oaiapp_1", "exp": time.time() + 600, "nonce": self.nonce, "sub": "u1", "email": "asha@example.com", **self.claims}
        return self._ok({"access_token": "a0", "refresh_token": "r0", "id_token": signed(claims), "expires_in": 3600, "scope": self.scopes})

    @staticmethod
    def _ok(d):
        return types.SimpleNamespace(status_code=200, json=lambda: d)

    def browser(self, address, **answer):
        """The user's browser: signs in and comes back to Viola."""
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(address).query).items()}
        self.page, self.nonce = q, q["nonce"]
        said = {"code": "c", "state": q["state"], "client_id": "oaiapp_1", **answer}
        go = lambda: urllib.request.urlopen(q["redirect_uri"] + "?" + urllib.parse.urlencode({k: v for k, v in said.items() if v}), timeout=5).read()  # noqa: E731
        threading.Thread(target=lambda: _quiet(go), daemon=True).start()


def _quiet(go):
    try:
        go()
    except OSError:
        pass


class SignIn(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        plan._kept.update(at=-1.0, data={})
        self.use(OpenAI())
        for p in (mock.patch.object(plan, "FILE", Path(self.dir.name) / "chatgpt.json"), mock.patch.object(plan, "_http", lambda: self.openai)):
            p.start()
            self.addCleanup(p.stop)

    def use(self, openai):
        self.openai = openai

    def test_the_whole_way(self):
        self.assertEqual(plan.sign_in(self.openai.browser), "asha@example.com")
        page, (_, asked) = self.openai.page, self.openai.asked[0]
        self.assertEqual((page["client_id"], page["agent_name_hint"], page["resource"]), ("dynamic_agent_client", "Viola", plan.API))
        self.assertTrue(page["redirect_uri"].startswith("http://127.0.0.1:") and page["ext_agent_host_id"].startswith("urn:uuid:"))
        self.assertEqual((asked["client_id"], asked["redirect_uri"]), ("oaiapp_1", page["redirect_uri"]))
        self.assertTrue(plan.signed_in())
        self.assertEqual(plan.token(), "a0")
        text = plan.FILE.read_text(encoding="utf-8")
        if os.name == "nt":  # it can't be read in the file, not even after taking the base64 off
            self.assertNotIn(b"refresh_token", base64.b64decode(json.loads(text)["sealed"]))

    def test_the_second_time_it_is_the_same_program_on_the_same_pc(self):
        plan.sign_in(self.openai.browser)
        first = self.openai.page
        plan.sign_in(lambda a: self.openai.browser(a, client_id=""))
        self.assertEqual((self.openai.page["client_id"], self.openai.page["ext_agent_host_id"]), ("oaiapp_1", first["ext_agent_host_id"]))
        self.assertNotIn("agent_name_hint", self.openai.page)
        self.assertIn("id_token_hint", self.openai.page)

    def test_what_must_not_be_accepted(self):
        for wrong in ({"nonce": "other"}, {"aud": "someone"}, {"exp": 5}, {"iss": "https://evil.example"}):
            self.use(OpenAI(**wrong))
            with self.assertRaises(plan.PlanError):
                plan.sign_in(self.openai.browser)
            self.assertFalse(plan.signed_in())

    def test_a_wrong_signature(self):
        good = signed({"iss": plan.AUTH, "aud": "c", "exp": time.time() + 60, "nonce": "n", "sub": "u"})
        self.assertEqual(plan._identity(good, "c", "n")["sub"], "u")
        head, _, seal = good.split(".")
        with self.assertRaises(plan.PlanError):
            plan._identity(".".join((head, b64(b'{"sub":"x"}'), seal)), "c", "n")

    def test_not_allowed(self):
        with self.assertRaisesRegex(plan.PlanError, "didn't allow"):
            plan.sign_in(lambda a: self.openai.browser(a, error="access_denied", code=""))
        self.use(OpenAI(scopes="openid profile email"))
        with self.assertRaisesRegex(plan.PlanError, "allowed to use your plan"):
            plan.sign_in(self.openai.browser)
        self.assertFalse(plan.signed_in())

    def test_another_page_cannot_answer(self):
        server, box = plan._listen("right")
        self.addCleanup(server.server_close)
        for path, want in (("/auth/callback?state=wrong&code=x", {}), ("/other?state=right", {}), ("/auth/callback?state=right&code=y", {"state": "right", "code": "y"})):
            t = threading.Thread(target=server.handle_request)
            t.start()
            _quiet(lambda: urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}{path}", timeout=5).read())
            t.join()
            self.assertEqual(box, want)

    def test_it_renews_itself_once(self):
        plan.sign_in(self.openai.browser)
        plan._save({**plan._load(), "until": time.time() + 5})
        got = []
        crowd = [threading.Thread(target=lambda: got.append(plan.token())) for _ in range(5)]
        [t.start() for t in crowd], [t.join() for t in crowd]
        self.assertEqual((set(got), self.openai.refreshes, plan._load()["refresh_token"]), ({"new1"}, 1, "r1"))
        self.assertTrue(plan.signed_in())

    def test_taken_back_at_openai(self):
        plan.sign_in(self.openai.browser)
        self.openai.dead = True
        self.assertEqual(plan.token(fresh=True), "")
        self.assertFalse(plan.signed_in())
        self.assertEqual(plan._load()["client_id"], "oaiapp_1")  # signing in again finds the same registration

    def test_signing_out(self):
        plan.sign_in(self.openai.browser)
        self.assertTrue(plan.sign_out())
        self.assertIn("revoke", self.openai.asked[-1][0])
        self.assertEqual((plan.signed_in(), list(plan._load())), (False, ["host"]))


class Asking(unittest.TestCase):
    def answer(self, events, status=200):
        lines = [f"data: {json.dumps(e)}" for e in events]

        class Stream:
            status_code, text = status, json.dumps(events[0]) if events else ""
            __enter__, __exit__ = lambda s: s, lambda s, *a: False
            read = lambda s: b""  # noqa: E731
            iter_lines = lambda s: iter(lines)  # noqa: E731
        self.sent = []
        return types.SimpleNamespace(stream=lambda m, url, headers, json, timeout: self.sent.append((url, headers, json)) or Stream())

    def ask(self, events, status=200, **k):
        brains._cool.clear()
        with mock.patch.object(brains, "client", lambda: self.answer(events, status)), mock.patch.object(plan, "token", lambda fresh=False: "" if fresh else "tok"):
            return brains.ask("chatgpt:gpt-6-luna", "Reply in JSON", "go", ["UElD"], **k)

    def test_only_what_this_route_takes(self):
        said = [{"type": "response.output_text.delta", "delta": '{"a"'}, {"type": "response.output_text.delta", "delta": ":1}"}, {"type": "response.completed"}]
        self.assertEqual(self.ask(said), '{"a":1}')
        url, headers, body = self.sent[0]
        self.assertEqual((url, headers["Authorization"]), ("https://api.openai.com/v1/responses", "Bearer tok"))
        self.assertEqual((body["store"], body["stream"], body["instructions"]), (False, True, "Reply in JSON"))
        self.assertFalse({"max_output_tokens", "temperature", "service_tier", "metadata"} & set(body))
        self.assertEqual(body["input"][0]["content"][0]["type"], "input_image")

    def test_a_json_answer_needs_the_word_in_the_message(self):
        words = lambda as_json: str(plan.body("m", "Reply in JSON", "tap play", [], as_json, False)["input"]).lower()  # noqa: E731
        self.assertIn("json", words(True))
        self.assertNotIn("json", words(False))

    def test_enough_was_heard(self):
        self.assertEqual(self.ask([{"type": "response.output_text.delta", "delta": "one"}, {"type": "response.output_text.delta", "delta": "two"}], feed=lambda t: True), "one")

    def test_the_limit_and_a_cut_answer(self):
        with self.assertRaisesRegex(brains.Refused, "usage_limit"):
            self.ask([{"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}}])
        self.assertGreater(brains.wait_for("chatgpt:gpt-6-luna"), 600)
        with self.assertRaisesRegex(brains.Refused, "cut off"):
            self.ask([{"type": "response.output_text.delta", "delta": "half"}])

    def test_it_counts_as_paid_and_comes_first(self):
        with mock.patch.object(plan, "signed_in", lambda: True):
            self.assertEqual(brains.tiers()["chatgpt"], "paid")
            self.assertTrue(brains.chain("fast")[0].startswith("chatgpt:"))
        with mock.patch.object(plan, "signed_in", lambda: False):
            self.assertNotIn("chatgpt", brains.tiers())


class Pace(unittest.TestCase):
    """Typing at a chosen speed: races, forms that open later, "type it slowly"."""

    def test_the_step_gets_the_time_it_needs(self):
        import screen_agent

        self.assertEqual(screen_agent.typing_time({"action": "type", "text": "hello"}), 0)
        self.assertEqual(screen_agent.typing_time({"action": "type", "text": "x" * 100, "wpm": 60}), 70)
        self.assertGreater(screen_agent.typing_time({"action": "type", "text_of": 7, "wpm": 60}), 300)
        self.assertEqual(screen_agent.typing_time({"action": "type", "text": "x", "wpm": "fast"}), 0)

    def test_the_passage_keeps_its_number(self):
        import screen_plan

        old, new = "3 [text] The river\n4 [field, disabled] Type here", "2 [text] New\n3 [text] More\n5 [text] The river\n6 [field] Type here"
        self.assertEqual(screen_plan.renumber({"action": "type", "n": 4, "text_of": 3}, old, new), {"action": "type", "n": 6, "text_of": 5})

    def test_a_shut_field_is_no_reason_to_wait(self):
        import screen_plan

        shut, two = "1 [text] Go in 5\n4 [field, disabled] Type here", "4 [field, disabled] Type here\n5 [field] Search"
        self.assertEqual(screen_plan.shut_field(shut, "win the typing race"), "4")
        self.assertEqual(screen_plan.shut_field(shut, "fill in the form"), "")
        self.assertEqual(screen_plan.shut_field(shut.replace(", disabled", ""), "win the typing race"), "")
        self.assertEqual(screen_plan.shut_field(two, "win the typing race"), "")

    def test_winning_needs_speed_unless_a_number_was_named(self):
        import screen_plan

        for goal, asked, want in (("go slower but win the race", 60, 90), ("win the race at 50 wpm", 50, 50), ("type it slowly", 40, 40),
                                  ("win the typing race", 1000, 1000), ("win the race", "x", 0)):
            self.assertEqual(screen_plan.race_speed(goal, asked), want, goal)

    def test_a_test_for_humans_is_the_users(self):
        import screen_plan

        self.assertIn("typing challenge", open(screen_plan.__file__, encoding="utf-8").read())

if __name__ == "__main__":
    unittest.main()
