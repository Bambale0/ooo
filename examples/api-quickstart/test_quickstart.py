"""Offline checks for the commands in README.md."""
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from quickstart import list_models

HERE = Path(__file__).parent


class QuickstartTest(unittest.TestCase):
    def invoke(self, *args):
        env = os.environ | {"NEURONYCH_API_KEY": "sentinel-must-not-leak",
                            "NEURONYCH_API_BASE": "http://example.invalid"}
        return subprocess.run(
            [sys.executable, str(HERE / "quickstart.py"), *args],
            text=True, capture_output=True, timeout=5, env=env, check=False,
        )

    def test_examples_are_offline_and_describe_exact_paths(self):
        for command, path in (
            ("text", "/v1/chat/completions"),
            ("image", "/v1/images/generations"),
            ("edit", "/v1/images/edits"),
            ("video", "/v1/videos/generations"),
        ):
            with self.subTest(command=command):
                result = self.invoke(command)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("sentinel-must-not-leak", result.stdout + result.stderr)
                entry = json.loads(result.stdout)
                self.assertEqual(entry["mode"], "offline")
                self.assertEqual(entry["request"]["path"], path)
                self.assertIn("Idempotency-Key", entry["request"]["headers"])
                if command == "video":
                    self.assertEqual(entry["response_status"], 202)
                    self.assertEqual(
                        [row["response"]["status"] for row in entry["poll"]],
                        ["pending", "done"],
                    )
                    self.assertTrue(entry["download"]["path"].endswith("/content"))

    def test_models_sends_only_read_only_catalog_request(self):
        with patch("quickstart.build_opener") as build:
            opener = build.return_value
            opener.open.return_value = io.BytesIO(
                b'{"object":"list","data":[{"id":"gpt-6.1-sol","object":"model"}]}'
            )
            self.assertEqual(list_models("https://example.invalid"), ["gpt-6.1-sol"])
        request = opener.open.call_args.args[0]
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.full_url, "https://example.invalid/v1/models")
        self.assertFalse(request.has_header("Authorization"))
        self.assertIsNone(request.data)

    def test_live_models_refuses_insecure_origin(self):
        result = self.invoke("models")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HTTPS origin", result.stderr)
        self.assertNotIn("sentinel-must-not-leak", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
