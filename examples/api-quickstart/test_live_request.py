"""Exercise the actual Python request construction against a mock transport."""
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from live_request import run


class Result(io.BytesIO):
    status = 200
    headers = {"X-Request-Id": "request-id-12345"}


class LiveExampleTest(unittest.TestCase):
    def invoke(self, args):
        requests = []
        output, error = io.StringIO(), io.StringIO()

        def transport(request, timeout):
            requests.append((request, timeout))
            return Result(b'{"result":"mock response"}')

        with (
            patch("live_request.Path.read_bytes", return_value=b'{"model":"demo"}'),
            redirect_stdout(output),
            redirect_stderr(error),
        ):
            status = run(args, {"NEURONYCH_API_KEY": "test-key"}, transport)
        return status, requests, output.getvalue(), error.getvalue()

    def test_paid_operation_needs_explicit_opt_in(self):
        status, requests, _, error = self.invoke(["text"])
        self.assertEqual(status, 1)
        self.assertEqual(requests, [])
        self.assertIn("--allow-paid", error)

    def test_text_sends_the_saved_body_and_key_once(self):
        status, requests, result, error = self.invoke(
            ["text", "--allow-paid", "--key", "replay-same-id", "--body", "saved.json"],
        )
        self.assertEqual(status, 0)
        self.assertEqual(len(requests), 1)
        request, timeout = requests[0]
        self.assertTrue(request.full_url.endswith("/v1/chat/completions"))
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(request.get_header("Idempotency-key"), "replay-same-id")
        self.assertEqual(request.data, b'{"model":"demo"}')
        self.assertEqual(timeout, 120)
        self.assertEqual(json.loads(result)["result"], "mock response")
        self.assertIn("request-id-12345", error)
        self.assertNotIn("test-key", result + error)

    def test_video_status_is_a_read_only_get(self):
        status, requests, _, _ = self.invoke(["status", "--request-id", "video-id-12345"])
        self.assertEqual(status, 0)
        request, _ = requests[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertTrue(request.full_url.endswith("/v1/videos/video-id-12345"))
        self.assertIsNone(request.data)
