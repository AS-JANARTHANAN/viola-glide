"""The installed app from start to History, with a pretend provider and a pretend screen: no key, no desktop, no network."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="viola-test-"))
os.environ.update(VIOLA_DATA=str(ROOT), VIOLA_TAG="ViolaTest", VIOLA_SCREEN_JOBS="0", VIOLA_STORE_PATH=str(ROOT / "viola.db"))
for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY"):
    os.environ[name] = "stale-key-from-windows"  # must never be used
sys.path.insert(0, str(Path(__file__).parent))

import httpx  # noqa: E402

import viola_local as app  # noqa: E402  (first: it switches the other modules to local)
import brains  # noqa: E402
import screen_link  # noqa: E402

GOOD = "sk-proj-good-key-0123456789"
FREE = "AIzaFreeKey0123456789012345"
EMPTY = "sk-proj-no-credit-0123456789"
CALLS, SCRIPT = [], []
SHOT = brains.picture(__import__("PIL.Image", fromlist=["Image"]).new("RGB", (1280, 720)))


def provider(request: httpx.Request) -> httpx.Response:
    if b"desktop programs and websites by heart" in request.content:  # the how-to next to the first step
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"how":[]}'}}], "candidates": [{"content": {"parts": [{"text": '{"how":[]}'}]}}]})
    key = request.headers.get("authorization", "").removeprefix("Bearer ") or request.headers.get("x-goog-api-key", "")
    body = json.loads(request.content or b"{}")
    CALLS.append((request.url.host, key, body))
    if key == EMPTY:
        return httpx.Response(429, json={"error": {"code": "credit_balance_exhausted", "type": "insufficient_quota"}})
    if key not in (GOOD, FREE):
        return httpx.Response(400 if "google" in request.url.host else 401, json={"error": {"message": "bad key"}})
    if "gemini-pro-latest" in request.url.path:
        return httpx.Response(429, text='{"quotaId": "GenerateRequestsPerDayFreeTier"}')
    text = SCRIPT.pop(0) if SCRIPT else '{"do":"answer","text":"hello"}'
    if "streamGenerateContent" in str(request.url):
        rows = [{"candidates": [{"content": {"parts": [{"text": text[i:i + 9]}]}}]} for i in range(0, len(text), 9)]
        return httpx.Response(200, text="".join(f"data: {json.dumps(r)}\n\n" for r in rows))
    if body.get("stream"):
        rows = [{"choices": [{"delta": {"content": text[i:i + 9]}}]} for i in range(0, len(text), 9)]
        return httpx.Response(200, text="".join(f"data: {json.dumps(r)}\n\n" for r in rows) + "data: [DONE]\n\n")
    if "google" in request.url.host:
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]})
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})


class Hands:
    """Pretends to be this PC's screen: numbered elements, a state after every step."""

    def __init__(self):
        self.did, self.bar, self.sid, self.fid = [], [], "", 0
        self.screen = "Window: Editor (Editor)\n1 [button] New\n2 [button] Send\n3 [field] Title\n" + "\n".join(f"{i} [button] B{i}" for i in range(4, 18))
        self.end = screen_link.pair()[1].start(self.got)

    def state(self, cid, state="running", err=None):
        self.fid += 1
        self.end.send({"t": "state", "cmd_id": cid, "session": self.sid, "state": state, "screen": self.screen, "pkg": "editor.exe", "fid": self.fid,
                       "captured": time.time(), "moved": True, "error": err, "user_seq": 0, "mode": "drive", "shot": SHOT, "events": []})

    def got(self, m):
        if m["t"] == "start":
            self.sid = m["session"]
            self.end.send({"t": "reply", "id": m["id"], "ok": True})
            self.state("", "ready")
        elif m["t"] != "cmd":
            self.bar.append(m)
        elif m["action"] == "end":
            self.end.send({"t": "state", "state": "ended", "reason": m["text"], "session": self.sid})
        elif m["action"] not in ("say", "halt"):
            if m["action"] not in ("read", "mode"):
                self.did.append(m)
            self.state(m["id"])


def until(f, most=8.0):
    end = time.time() + most
    while time.time() < end:
        if f():
            return True
        time.sleep(0.02)
    return bool(f())


class Local(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        real = httpx.Client(transport=httpx.MockTransport(provider))
        brains._http = real
        cls.real_request, httpx.request = httpx.request, lambda method, url, **k: real.request(method, url, **k)
        import laptop_screen
        laptop_screen.start_link = lambda: None
        laptop_screen.prepare = lambda: None
        cls.hands = Hands()
        os.environ["VIOLA_LOG"] = "file"
        out = sys.stdout, sys.stderr
        threading.Thread(target=app.main, daemon=True).start()
        assert until(lambda: (ROOT / "link.json").is_file())
        sys.stdout, sys.stderr = out
        cls.link = json.loads((ROOT / "link.json").read_text())

    @classmethod
    def tearDownClass(cls):
        httpx.request = cls.real_request

    def call(self, op, secret=None, headers=(), **req):
        r = urllib.request.Request(f"http://127.0.0.1:{self.link['port']}/", json.dumps({"op": op, **req}).encode(),
                                   {"X-Viola": secret or self.link["secret"], **dict(headers)})
        return json.loads(urllib.request.urlopen(r, timeout=30).read())

    def test_1_only_the_window_may_ask(self):
        for secret, headers in (("wrong", ()), (None, {"Origin": "https://example.com"}.items())):
            for _ in range(5):  # Windows may drop the connection before the "no" is read: refused all the same, so ask again for the number
                with self.assertRaises((urllib.error.HTTPError, ConnectionError)) as e:
                    self.call("status", secret, headers)
                if isinstance(e.exception, urllib.error.HTTPError):
                    break
            self.assertEqual(getattr(e.exception, "code", 0), 403)

    def test_2_a_new_user(self):
        s = self.call("status")
        self.assertEqual((s["mode"], s["setup"], s["consent"], s["keys"]), ("none", False, False, []))
        self.assertEqual(self.call("glide")["error"], "consent")
        self.call("consent", yes=True)
        self.assertEqual(self.call("glide")["error"], "key")  # the stale Windows keys don't count
        self.assertEqual(self.call("profile", name="Asha")["name"], "Asha")

    def test_2b_a_locked_settings_file_is_not_an_empty_one(self):
        from unittest import mock

        real, left = Path.read_text, [2]

        def locked(path, *a, **k):
            if path == app.ENV and left[0]:
                left[0] -= 1
                raise PermissionError("in use")
            return real(path, *a, **k)

        want = app.settings()
        with mock.patch.object(Path, "read_text", locked):
            self.assertEqual(app.settings(), want)
        self.assertTrue(want)

    def test_3_keys(self):
        for key, state in (("hello", "invalid"), ("sk-proj-wrong-0123456789", "invalid"), (EMPTY, "no_credit"), ("mystery-key-0123456789", "which")):
            r = self.call("check_key", key=key, save=True)
            self.assertEqual((r["ok"], r["state"]), (False, state), key)
        self.assertEqual(self.call("status")["mode"], "none")  # nothing that failed was kept
        r = self.call("check_key", key=FREE, save=True)
        self.assertEqual((r["ok"], r["state"], r["provider"]), (True, "free", "gemini"))
        self.assertEqual(self.call("status")["mode"], "free")
        r = self.call("check_key", key=f' "{GOOD}" ', save=True)
        self.assertEqual((r["state"], r["provider"]), ("paid", "openai"))
        s = self.call("profile", setup=True)
        self.assertEqual((s["mode"], s["setup"]), ("paid", True))
        self.assertNotIn(GOOD, json.dumps(s))
        self.assertNotIn("stale-key-from-windows", [k for _h, k, _b in CALLS])

    def test_4_chat(self):
        SCRIPT[:] = ['{"do":"answer","text":"A screen helper."}']
        thread = self.call("say", text="what are you?")["thread"]
        self.assertTrue(until(lambda: len(self.call("messages", thread=thread)["messages"]) == 2))
        self.assertEqual(self.call("messages", thread=thread)["messages"][1]["text"], "A screen helper.")

    def test_5_a_task_from_the_chat_ends_up_in_history(self):
        self.hands.did.clear()
        SCRIPT[:] = ['{"do":"glide","device":"laptop","goal":"make a new document called Plan and tell me"}',
                     '{"plan":["new","title"],"at":1,"actions":[{"action":"tap","n":1},{"action":"type","n":3,"text":"Plan"}]}',
                     '{"actions":[{"action":"done","summary":"The document Plan is open."}]}']
        thread = self.call("say", text="make a new document called Plan and tell me")["thread"]
        self.assertTrue(until(lambda: len(self.call("messages", thread=thread)["messages"]) == 2), open(ROOT / "viola.log").read()[-1500:])
        got = self.call("messages", thread=thread)["messages"]
        self.assertEqual([m["who"] for m in got], ["you", "viola"])
        self.assertEqual(got[1]["text"], "The document Plan is open.")
        self.assertEqual(len(got[1]["steps"]), 2)
        self.assertEqual([m["action"] for m in self.hands.did], ["tap", "type"])
        self.assertTrue(any(m["t"] == "caption" and "Plan is open" in m["text"] for m in self.hands.bar))
        self.assertTrue(self.call("status")["live"])

    def test_6_typed_in_the_bar_goes_on_in_the_same_session(self):
        self.hands.did.clear()
        SCRIPT[:] = ['{"actions":[{"action":"tap","n":5}]}', '{"actions":[{"action":"done","summary":"Pressed B5."}]}']
        before = len(self.call("threads")["threads"])
        self.hands.end.send({"t": "typed", "session": self.hands.sid, "text": "press b5 and then finish up"})
        self.assertTrue(until(lambda: any("Pressed B5" in m.get("text", "") for m in self.hands.bar)))
        self.assertEqual(len(self.call("threads")["threads"]), before)
        newest = self.call("threads")["threads"][0]["id"]
        self.assertTrue(until(lambda: self.call("messages", thread=newest)["messages"][-1]["text"] == "Pressed B5."))

    def test_6b_a_switch_is_pressed_once(self):
        """A small model that doesn't notice that it is done must not switch the thing back."""
        self.hands.did.clear(); self.hands.bar.clear()
        before, self.hands.screen = self.hands.screen, "Window: Editor (Editor)\n1 [check] Show Axes\n" + "\n".join(f"{i} [button] B{i}" for i in range(4, 18))
        self.addCleanup(setattr, self.hands, "screen", before)
        SCRIPT[:] = ['{"actions":[{"action":"tap","n":1,"name":"Show Axes"}]}'] * 3
        self.hands.end.send({"t": "typed", "session": self.hands.sid, "text": "hide the axes"})
        self.assertTrue(until(lambda: any("Done: Show Axes (it is off now)" in m.get("text", "") for m in self.hands.bar)), self.hands.bar)
        self.assertEqual([m["action"] for m in self.hands.did], ["tap"])

    def test_6c_a_small_wish_needs_one_reply(self):
        self.hands.did.clear(); self.hands.bar.clear()
        SCRIPT[:] = ['{"actions":[{"action":"tap","n":2,"name":"B7"},{"action":"done","summary":"B7 is on."}]}'.replace('"n":2', '"n":7')]
        self.hands.end.send({"t": "typed", "session": self.hands.sid, "text": "switch b7 on"})
        self.assertTrue(until(lambda: any("B7 is on" in m.get("text", "") for m in self.hands.bar)), self.hands.bar)
        self.assertEqual(SCRIPT, [])

    def test_7_sending_waits_for_the_answer_in_the_bubble(self):
        self.hands.did.clear(); self.hands.bar.clear()
        for answer in ("no", "click yes"):
            SCRIPT[:] = ['{"actions":[{"action":"confirm","n":2,"summary":"send the plan"}]}', '{"actions":[{"action":"done","summary":"Sent."}]}']
            self.hands.bar.clear()
            self.hands.end.send({"t": "typed", "session": self.hands.sid, "text": f"send the plan to the team ({answer})"})
            self.assertTrue(until(lambda: any(m["t"] == "ask" for m in self.hands.bar)))
            time.sleep(0.2)
            self.assertEqual(self.hands.did, [])
            q = next(m for m in self.hands.bar if m["t"] == "ask")
            if answer == "no":
                self.hands.end.send({"t": "typed", "session": self.hands.sid, "text": "no"})
                self.assertTrue(until(lambda: any("declined" in m.get("text", "") for m in self.hands.bar)))
                self.assertEqual(self.hands.did, [])
            else:
                self.hands.end.send({"t": "answer", "session": self.hands.sid, "id": q["id"], "yes": True})
                self.assertTrue(until(lambda: any(m["action"] == "tap" and m.get("approved_order") for m in self.hands.did)))
                self.assertTrue(until(lambda: any("Sent." in m.get("text", "") for m in self.hands.bar)))

    def test_8_stop_ends_the_session_and_the_next_one_is_new(self):
        before = len(self.call("threads")["threads"])
        self.call("stop")
        self.assertTrue(until(lambda: not self.call("status")["live"]))
        self.hands.bar.clear()
        self.assertTrue(self.call("glide")["ok"])
        self.assertTrue(until(lambda: any(m["t"] == "compose" for m in self.hands.bar)))  # the input box opens, ready to type
        SCRIPT[:] = ['{"actions":[{"action":"tap","n":6}]}', '{"actions":[{"action":"done","summary":"Second session."}]}']
        self.hands.end.send({"t": "typed", "session": self.hands.sid, "text": "press b6 and then finish up"})
        self.assertTrue(until(lambda: len(self.call("threads")["threads"]) == before + 1))
        self.assertTrue(until(lambda: any("Second session" in m.get("text", "") for m in self.hands.bar)))
        self.call("stop")

    def test_9_a_dead_key_is_said_in_plain_words(self):
        self.assertTrue(until(lambda: not self.call("status")["live"]))
        self.call("forget_key", provider="gemini")
        brains._cool.clear()
        app.save(OPENAI_API_KEY=EMPTY)
        os.utime(ROOT / ".env", (time.time() + 5, time.time() + 5))
        thread = self.call("say", text="tell me a joke")["thread"]
        self.assertTrue(until(lambda: len(self.call("messages", thread=thread)["messages"]) == 2))
        self.assertIn("credit", self.call("messages", thread=thread)["messages"][1]["text"])


class Waiting(unittest.TestCase):
    def test_wait_zero_answers_at_once(self):
        import time
        t = time.time()
        app.OPS["events"]({"after": 10 ** 6, "wait": 0})
        self.assertLess(time.time() - t, 0.5)


if __name__ == "__main__":
    unittest.main(verbosity=1)
