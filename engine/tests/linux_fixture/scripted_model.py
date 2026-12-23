"""A chat server that gives prepared answers, so that `viola run` can be checked without an AI service."""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

STEPS = [
    {"action": "type", "on": "Item", "text": "milk"},
    {"action": "tap", "on": "Add"},
    {"action": "done", "summary": "milk is on the list"},
]


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        system, user = (m["content"] for m in body["messages"][:2])
        if "You check another agent's work" in system:
            reply = {"ok": bool(re.search(r"Items:.*milk", user)), "why": "looked for milk in the list"}
        else:
            reply = dict(STEPS.pop(0)) if STEPS else {"action": "ask", "question": "The script is over."}
            if "on" in reply:
                found = re.findall(rf"^(\d+) \[[^\]]+\] {re.escape(reply.pop('on'))}(?: =.*)?$", user, re.M)
                reply["n"] = int(found[-1]) if found else 0
        out = {"choices": [{"message": {"content": json.dumps(reply)}}], "usage": {"total_tokens": 1}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


HTTPServer(("127.0.0.1", int(sys.argv[1])), Model).serve_forever()
