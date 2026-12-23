"""Exercise the provider checks offline, including unsafe server responses."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
import sys
from threading import Barrier, Event
import unittest
from unittest.mock import Mock, patch

from agent import keycheck as kc


PLACEHOLDER = "YOUR_TEST_KEY"


class Response:
    """Supply only the HTTP response fields used by the checks."""

    def __init__(self, code, text="", headers=None, data=None):
        self.status_code = code
        self.text = text
        self.headers = headers or {}
        self.data = data

    def json(self):
        return self.data


class KeyChecks(unittest.TestCase):
    def test_optional_runtime_dependency(self):
        fake = Mock()
        fake.request.return_value = Response(200)
        with patch.dict(sys.modules, {"httpx": fake}):
            self.assertEqual(kc.openai(PLACEHOLDER).state, "paid")
        fake.request.assert_called_once()
        with patch.dict(sys.modules, {"httpx": None}):
            self.assertEqual(kc.openai(PLACEHOLDER).state, "unknown")

    def test_single_requests(self):
        bearer = {"Authorization": f"Bearer {PLACEHOLDER}"}
        messages = [{"role": "user", "content": "hi"}]
        cases = [
            (kc.gemini, "POST",
             "https://generativelanguage.googleapis.com/v1beta/models/gemini-pro-latest:generateContent",
             {"x-goog-api-key": PLACEHOLDER},
             {"contents": [{"parts": [{"text": "hi"}]}], "generationConfig": {"maxOutputTokens": 1}}),
            (kc.groq, "POST", "https://api.groq.com/openai/v1/chat/completions", bearer,
             {"model": "openai/gpt-oss-20b", "messages": messages, "max_tokens": 1}),
            (kc.openai, "POST", "https://api.openai.com/v1/chat/completions", bearer,
             {"model": "gpt-6.1-terra", "messages": messages, "max_completion_tokens": 16, "reasoning_effort": "none"}),
            (kc.anthropic, "POST", "https://api.anthropic.com/v1/messages",
             {"x-api-key": PLACEHOLDER, "anthropic-version": "2023-06-01"},
             {"model": "claude-haiku-5-5", "messages": messages, "max_tokens": 1}),
            (kc.openrouter, "GET", "https://openrouter.ai/api/v1/key", bearer, None),
            (kc.ollama, "GET", "http://127.0.0.1:11434/api/tags", None, None),
        ]
        for check, method, url, headers, body in cases:
            with self.subTest(provider=check.__name__):
                http = Mock(return_value=Response(503))
                result = check(PLACEHOLDER, http=http) if headers else check(http=http)
                self.assertEqual(result.provider, check.__name__)
                self.assertEqual(result.state, "unknown")
                self.assertTrue(result.detail)
                self.assertGreaterEqual(result.ms, 0)
                expected = {"timeout": 8}
                if headers:
                    expected["headers"] = headers
                if body:
                    expected["json"] = body
                http.assert_called_once_with(method, url, **expected)

    def test_tiers_and_errors(self):
        cases = [
            (kc.gemini, Response(200), "paid"),
            (kc.gemini, Response(400), "invalid"),
            (kc.gemini, Response(403), "invalid"),
            (kc.gemini, Response(429, "GenerateRequests-FreeTier"), "free"),
            (kc.openai, Response(200), "paid"),
            (kc.openai, Response(429, "insufficient_quota"), "no_credit"),
            (kc.anthropic, Response(200), "paid"),
            (kc.anthropic, Response(400, "Credit balance is too low"), "no_credit"),
            (kc.anthropic, Response(400, "Bad request"), "unknown"),
            (kc.openrouter, Response(200, data={"data": {"is_free_tier": True}}), "free"),
            (kc.openrouter, Response(200, data={"data": {"is_free_tier": False}}), "paid"),
            (kc.openrouter, Response(200, data={"data": {"is_free_tier": "false"}}), "unknown"),
            (kc.openrouter, Response(200, data={}), "unknown"),
        ]
        for check in (kc.gemini, kc.groq, kc.openai, kc.anthropic, kc.openrouter):
            cases.append((check, Response(401, PLACEHOLDER), "invalid"))
            cases.append((check, Response(429, PLACEHOLDER), "rate_limited"))
        for check, response, state in cases:
            with self.subTest(provider=check.__name__, code=response.status_code, state=state):
                status = check(PLACEHOLDER, http=Mock(return_value=response))
                self.assertEqual(status.state, state)
                self.assertNotIn(PLACEHOLDER, repr(status))

    def test_openai_says_which_limit(self):
        """A spend limit on the key is not an empty account: each cause gets its own words."""
        for code, text in kc.OPENAI_STOPS.items():
            with self.subTest(code=code):
                body = '{"error":{"type":"insufficient_quota","code":"%s","message":"%s"}}' % (code, PLACEHOLDER)
                status = kc.openai(PLACEHOLDER, Mock(return_value=Response(429, body)))
                self.assertEqual((status.state, status.detail), ("no_credit", text))
                self.assertNotIn(PLACEHOLDER, repr(status))
        self.assertEqual(len(set(kc.OPENAI_STOPS.values())), 5)

    def test_groq_headers(self):
        for count, state in [(100, "free"), (1000, "free"), (1001, "paid")]:
            with self.subTest(count=count):
                headers = {"X-RateLimit-Limit-Requests": str(count),
                           "x-ratelimit-remaining-requests": "0",
                           "x-ratelimit-limit-tokens": "8000", "Other": PLACEHOLDER}
                status = kc.groq(PLACEHOLDER, Mock(return_value=Response(200, headers=headers)))
                self.assertEqual(status.state, state)
                self.assertEqual(status.limits, {
                    "requests_per_day": count, "requests_left": 0, "tokens_per_minute": 8000,
                })
        for headers in ({}, {"x-ratelimit-limit-requests": PLACEHOLDER}):
            status = kc.groq(PLACEHOLDER, Mock(return_value=Response(200, headers=headers)))
            self.assertEqual((status.state, status.limits), ("unknown", {}))

    def test_local_client_and_elapsed_time(self):
        class Client:
            request = Mock(return_value=Response(200))

        with patch.object(kc, "perf_counter", side_effect=[10, 10.125]):
            status = kc.ollama(http=Client())
        self.assertEqual((status.state, status.ms), ("local", 125))
        Client.request.assert_called_once_with("GET", "http://127.0.0.1:11434/api/tags", timeout=8)

    def test_parallel_and_skip_empty(self):
        ready = Barrier(3, timeout=2)

        def http(*args, **kwargs):
            ready.wait()
            return Response(200)

        keys = {"gemini": PLACEHOLDER, "OPENAI_API_KEY": PLACEHOLDER, "groq": "", "ollama": True}
        results = kc.check_all(keys, http=http)
        self.assertEqual({s.provider: s.state for s in results},
                         {"gemini": "paid", "openai": "paid", "ollama": "local"})
        self.assertEqual(kc.check_all({}, http=http), [])

    def test_deadline_even_if_transport_ignores_timeout(self):
        release = Event()

        def slow(*args, **kwargs):
            release.wait(2)
            return Response(200)

        try:
            with patch.object(kc, "_TIMEOUT", 0.05):
                status, = kc.check_all({"openai": PLACEHOLDER}, http=slow)
            self.assertEqual((status.state, status.ms), ("unknown", 50))
        finally:
            release.set()

    def test_errors_and_command_output_are_safe(self):
        env = {name: PLACEHOLDER for name in (
            "GOOGLE_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"
        )}
        http = Mock(side_effect=OSError(PLACEHOLDER))
        output = StringIO()
        with patch.dict(os.environ, env, clear=True), redirect_stdout(output), redirect_stderr(output):
            results = kc.check_all(dict(env, ollama=True), http=http)
            kc.main(http=http)
        self.assertEqual(len(results), 6)
        self.assertTrue(all(s.state == "unknown" for s in results))
        self.assertNotIn(PLACEHOLDER, repr(results) + output.getvalue())
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 6)
        self.assertEqual({line.split()[0] for line in lines},
                         {"gemini", "groq", "openai", "anthropic", "openrouter", "ollama"})
        for line in lines:
            self.assertRegex(line, r"^(\w+ YOUR…|ollama \(local\)) unknown \{\} \d+ ms$")
        self.assertEqual(kc.mask("YOUR"), "…")
