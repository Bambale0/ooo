"""Classification of native diagnostics without changing the legacy log event."""

import json
import unittest
from types import SimpleNamespace

import httpx

from app.inference.diagnostics import NativeRequestTrace
from app.inference.images import ImageResultDimensionsMismatch


class NativeFailureClassificationTests(unittest.TestCase):
    def test_failure_kind_is_allowlisted_and_matches_log(self):
        cases = [
            (ValueError("content_policy_violation"), "provider_policy_rejection", "policy_rejection"),
            (ValueError("provider_response_invalid"), "response_body_or_usage", "response_validation"),
            (ImageResultDimensionsMismatch((64, 64), (128, 128)), "response_body_or_usage", "response_validation"),
            (ValueError("invalid_image_count"), "response_body_or_usage", "response_validation"),
            (httpx.ReadTimeout("PRIVATE"), "awaiting_headers", "transport"),
            (json.JSONDecodeError("PRIVATE", "PRIVATE", 0), "response_body_or_usage", "response_decode"),
            (ValueError("PRIVATE"), "response_body_or_usage", "other"),
        ]
        for error, phase, expected in cases:
            with self.subTest(expected=expected, error=type(error).__name__):
                attempt = SimpleNamespace(raw_error=None)
                trace = NativeRequestTrace(context={"trace_id": "fixture"})
                with self.assertLogs("app.inference.diagnostics", level="WARNING") as logs:
                    trace.failed(attempt, error, phase=phase)
                event = json.loads(attempt.raw_error)
                self.assertEqual(event.get("failure_kind"), expected)
                self.assertEqual(logs.records[0].failure_kind, expected)
                self.assertEqual(logs.records[0].getMessage(), "native_inference_transport_or_decode_failed")
                self.assertNotIn("PRIVATE", attempt.raw_error + "".join(logs.output))
