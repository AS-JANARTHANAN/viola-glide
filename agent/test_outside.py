"""The Claude app thinks, Glide moves: the tools, the hand-over of every step, and the extension file. Nothing touches the screen."""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("VIOLA_STORE", "local")
os.environ.setdefault("VIOLA_LOCAL", "1")

import outside
import screen_plan as sp
import viola_mcp

SCREEN = "Window: Notes\n1 [button] New\n2 [button] Save"


def task(goal="save it"):
    return types.SimpleNamespace(goal=goal, result="", over=False)


class HandOver(unittest.TestCase):
    def setUp(self):
        for q in (outside._asked, outside._given):
            while not q.empty():
                q.get_nowait()
        outside._job, outside._turn = None, {}

    def begin(self, rounds):
        """A Glide task that asks `rounds` times and then is finished."""
        self.got = []

        def go(goal):
            job = task(goal)

            def work():
                for i in range(rounds):
                    acts, who = sp.decide(goal, [f"step {i}"] if i else [], {"screen": SCREEN})
                    self.got.append(([dict(a) for a in acts], who))
                job.result = "It is saved."
            threading.Thread(target=work, daemon=True).start()
            return job, ""
        return go

    def test_a_whole_task(self):
        first = outside.start("save it", self.begin(2))
        self.assertIn("2 [button] Save", first["text"])
        self.assertIn("ACTIONS", first["text"])
        second = outside.steps({"actions": [{"action": "tap", "n": 2, "name": "Save"}]})
        self.assertIn("step 1", second["text"])
        self.assertNotIn("ACTIONS", second["text"])  # the rules are sent once
        end = outside.steps({"actions": [{"action": "done", "summary": "It is saved."}]})
        self.assertEqual((end["finished"], end["text"]), (True, "Finished: It is saved."))
        acts, who = self.got[0]
        self.assertEqual((acts[0]["action"], acts[0]["n"], who), ("tap", 2, "Claude"))

    def test_steps_that_do_not_fit_are_asked_again(self):
        outside.start("save it", self.begin(1))
        again = outside.steps({"actions": [{"action": "tap", "n": 9, "name": "Send"}]})
        self.assertIn("could not be used", again["text"])
        self.assertTrue(outside.steps({"actions": [{"action": "tap", "n": 2, "name": "Save"}]})["finished"])

    def test_an_empty_list_only_looks(self):
        first = outside.start("save it", self.begin(1))
        self.assertIn(outside.steps({"actions": []})["text"], first["text"])
        self.assertEqual(self.got, [])

    def test_one_at_a_time_and_only_its_own_task(self):
        outside.start("save it", self.begin(1))
        self.assertIn("busy", outside.start("another", self.begin(1))["error"])
        self.assertTrue(outside.mine("save it"))
        self.assertFalse(outside.mine("something the user said to Viola"))

    def test_claude_goes_away(self):
        outside._job = task()
        with mock.patch.object(outside, "IDLE", 0.1), self.assertRaises(outside.Gone):
            outside.ask("", "", [])

    def test_a_task_that_asks_before_it_is_noted(self):
        def slow(goal):  # a busy PC: the task's first question comes before start() has the task in its hand
            job, why = self.begin(1)(goal)
            time.sleep(0.3)
            return job, why
        self.assertIn("2 [button] Save", outside.start("save it", slow)["text"])
        self.assertTrue(outside.steps({"actions": [{"action": "done", "summary": "It is saved."}]})["finished"])
        self.assertEqual(self.got[0][1], "Claude")

    def test_nothing_runs(self):
        self.assertIn("error", outside.steps({"actions": []}))
        self.assertIn("error", outside.start(" ", self.begin(1)))


class Tools(unittest.TestCase):
    def test_over_stdin_like_the_claude_app_does(self):
        asked = []

        class Viola(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                asked.append((self.headers["X-Viola"], req))
                out = json.dumps({"text": "1 [button] வணக்கம்", "shots": ["QUJD"]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
        server = http.server.HTTPServer(("127.0.0.1", 0), Viola)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "link.json").write_text(json.dumps({"port": server.server_address[1], "secret": "s3"}), encoding="utf-8")
            says = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"},
                    {"id": 3, "method": "tools/call", "params": {"name": "glide", "arguments": {"task": "திற"}}}, {"id": 4, "method": "nope"}]
            run = subprocess.run([sys.executable, viola_mcp.__file__, d], input="\n".join(json.dumps({"jsonrpc": "2.0", **s}) for s in says).encode(), capture_output=True, timeout=30)
        back = {r["id"]: r for r in map(json.loads, run.stdout.splitlines())}
        self.assertEqual(sorted(back), [1, 2, 3, 4])
        self.assertEqual({t["name"] for t in back[2]["result"]["tools"]}, {"glide", "glide_steps", "glide_stop"})
        self.assertEqual(back[3]["result"]["content"][0]["text"], "1 [button] வணக்கம்")
        self.assertEqual(back[3]["result"]["content"][1], {"type": "image", "data": "QUJD", "mimeType": "image/jpeg"})
        self.assertEqual(back[4]["error"]["code"], -32601)
        self.assertIn({"op": "hands", "do": "hello"}, [r for _, r in asked])
        self.assertIn(("s3", {"op": "hands", "do": "start", "goal": "திற"}), asked)

    def test_it_reports_in_once_viola_is_open(self):
        answers = [{"error": viola_mcp.CLOSED}, {"error": viola_mcp.CLOSED}, {"ok": True}]
        with mock.patch.object(viola_mcp, "ask_viola", side_effect=answers) as asked:
            viola_mcp.hello(Path("."), rest=0)
        self.assertEqual(asked.call_count, 3)

    def test_viola_is_closed(self):
        with tempfile.TemporaryDirectory() as d:
            got = viola_mcp.call(Path(d), "glide", {"task": "x"})
        self.assertTrue(got["isError"])
        self.assertIn("open Viola", got["content"][0]["text"])

    def test_the_extension(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(outside.paths, "DATA", Path(d)), mock.patch.object(outside, "_downloads", lambda: Path(d)):
            opened, shown, known = [], [], {"claude"}
            with mock.patch.object(outside, "_known", lambda name: name in known):
                text = outside.connect(opened.append, shown.append)["text"]
                for step in ("Desktop app", "Manage", "Advanced settings", "Install Extension", "Downloads"):
                    self.assertIn(step, text)
                known.add(".mcpb")
                self.assertEqual(outside.connect(opened.append, shown.append)["state"], "ok")
                self.assertEqual((len(opened), len(shown)), (1, 1))
                known.clear()
                self.assertIn("claude.ai/download", outside.connect(opened.append, shown.append)["text"])
            with zipfile.ZipFile(opened[0]) as z:
                about = json.loads(z.read("manifest.json"))
                self.assertIn("viola_mcp.py", z.namelist())
            self.assertEqual(about["server"]["mcp_config"]["args"], ["${__dirname}/viola_mcp.py", d])


if __name__ == "__main__":
    unittest.main()
