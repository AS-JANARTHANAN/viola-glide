"""Exercise PC first-run consent checks offline using a temporary consent file."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

AGENT_DIR = str(Path(__file__).resolve().parent)
if AGENT_DIR not in sys.path:
    sys.path.insert(0, AGENT_DIR)

import laptop_screen as ls  # noqa: E402


EXPECTED_ERROR = (
    "Viola isn't allowed to see and use this PC yet. Open the Viola window on the PC "
    "and press Allow for the screen and for mouse and keyboard."
)


class FakeSession:
    """Minimal Session stand-in so start() never touches Windows UI or locks."""

    def __init__(self, sid, url="", goal="", room="", start_id=""):
        self.sid = sid
        self.url = url
        self.goal = goal
        self.room = room
        self.start_id = start_id
        self.ended = False
        self.finish = Mock()


class ConsentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "consent.json"
        env = patch.dict(os.environ, {"VIOLA_CONSENT_FILE": str(self.path)}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        current = patch.dict(ls.CURRENT, {"session": None}, clear=False)
        current.start()
        self.addCleanup(current.stop)

    def write_consent(self, payload):
        if isinstance(payload, str):
            self.path.write_text(payload, encoding="utf-8")
        else:
            self.path.write_text(json.dumps(payload), encoding="utf-8")

    def test_missing_file_refuses_and_opens_window(self):
        open_app = Mock()
        session = Mock(side_effect=FakeSession)
        with patch.object(ls, "_open_app", open_app), patch.object(ls, "Session", session):
            self.assertEqual(ls.consent(), {"screen": False, "control": False, "mic": False})
            with self.assertRaises(RuntimeError) as ctx:
                ls.start("s1")
        self.assertEqual(str(ctx.exception), EXPECTED_ERROR)
        open_app.assert_called_once_with("consent")
        session.assert_not_called()
        self.assertIsNone(ls.CURRENT["session"])

    def test_only_screen_refuses(self):
        self.write_consent({"v": 1, "screen": True, "control": False, "mic": True})
        open_app = Mock()
        session = Mock(side_effect=FakeSession)
        with patch.object(ls, "_open_app", open_app), patch.object(ls, "Session", session):
            self.assertEqual(ls.consent(), {"screen": True, "control": False, "mic": True})
            with self.assertRaises(RuntimeError) as ctx:
                ls.start("s1")
        self.assertEqual(str(ctx.exception), EXPECTED_ERROR)
        open_app.assert_called_once_with("consent")
        session.assert_not_called()

    def test_screen_and_control_start(self):
        self.write_consent({"v": 1, "screen": True, "control": True, "mic": False})
        open_app = Mock()
        session = Mock(side_effect=FakeSession)
        with patch.object(ls, "_open_app", open_app), \
                patch.object(ls, "Session", session), \
                patch.object(ls, "tuck_viola_app"), \
                patch.object(ls, "_log"), \
                patch.object(ls.sync_paths, "enabled", return_value=False):
            self.assertEqual(ls.consent(), {"screen": True, "control": True, "mic": False})
            result = ls.start("s1", url="https://example.com", goal="demo")
        self.assertEqual(result, {"started": "s1"})
        open_app.assert_not_called()
        session.assert_called_once_with("s1", "https://example.com", "demo", "", "")
        self.assertIsNotNone(ls.CURRENT["session"])
        self.assertEqual(ls.CURRENT["session"].sid, "s1")

    def test_broken_file_refuses(self):
        cases = [
            "{not json",
            "",
            "[]",
            {"v": 2, "screen": True, "control": True, "mic": True},
            {"v": True, "screen": True, "control": True, "mic": True},
            {"v": 1, "screen": "true", "control": "true", "mic": "true"},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                self.write_consent(payload)
                open_app = Mock()
                session = Mock(side_effect=FakeSession)
                with patch.object(ls, "_open_app", open_app), patch.object(ls, "Session", session):
                    self.assertEqual(ls.consent(), {"screen": False, "control": False, "mic": False})
                    with self.assertRaises(RuntimeError) as ctx:
                        ls.start("s1")
                self.assertEqual(str(ctx.exception), EXPECTED_ERROR)
                open_app.assert_called_once_with("consent")
                session.assert_not_called()

    def test_existing_session_untouched_when_refused(self):
        existing = FakeSession("old")
        ls.CURRENT["session"] = existing
        open_app = Mock(side_effect=OSError("launch failed"))
        session = Mock(side_effect=FakeSession)
        with patch.object(ls, "_open_app", open_app), patch.object(ls, "Session", session):
            with self.assertRaises(RuntimeError) as ctx:
                ls.start("new")
        self.assertEqual(str(ctx.exception), EXPECTED_ERROR)
        open_app.assert_called_once_with("consent")
        existing.finish.assert_not_called()
        session.assert_not_called()
        self.assertIs(ls.CURRENT["session"], existing)

    def test_open_app_consent_route_desktop_and_web_fallback(self):
        fake_engine = Path(self.temp.name) / "viola.exe"
        fake_window = Path(self.temp.name) / "ViolaDesktop.exe"
        fake_window.write_bytes(b"")
        popen = Mock()
        with patch.dict(os.environ, {"VIOLA_ENGINE": str(fake_engine)}, clear=False), \
                patch.object(subprocess, "Popen", popen):
            ls._open_app("consent")
        popen.assert_called_once()
        args = popen.call_args[0][0]
        self.assertEqual(args, [str(fake_window), "--consent"])

        fake_window.unlink()
        fake_conn = Mock()
        fake_conn.__enter__ = Mock(return_value=fake_conn)
        fake_conn.__exit__ = Mock(return_value=False)
        open_browser = Mock()
        with patch.dict(os.environ, {"VIOLA_ENGINE": str(fake_engine)}, clear=False), \
                patch.object(socket, "create_connection", return_value=fake_conn), \
                patch.object(Path, "exists", return_value=False), \
                patch.object(ls.webbrowser, "open", open_browser):
            ls._open_app("consent")
        open_browser.assert_called_once_with("http://127.0.0.1:47617/")
