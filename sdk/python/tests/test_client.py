import asyncio
import json
import unittest

import httpx
import neironych_sdk


class TestClient(unittest.TestCase):
    def make_client(self, handle):
        return neironych_sdk.Client("https://api.example.test", "fake-token", transport=httpx.MockTransport(handle))

    def test_video_submit_and_public_reads(self):
        requests = []

        def handle(request):
            requests.append(request)
            if request.method == "POST":
                self.assertEqual(request.headers["idempotency-key"], "persisted-1")
                self.assertEqual(json.loads(request.content), {"model": "chosen-model", "prompt": "test"})
                return httpx.Response(202, json={"request_id": "job-1"})
            if request.url.path.endswith("/content"):
                return httpx.Response(200, content=b"video")
            if request.url.path == "/v1/videos/job-1":
                return httpx.Response(200, json={"request_id": "job-1", "status": "done"})
            return httpx.Response(200, json={"object": "list", "data": [{"id": "chosen-model"}]})

        with self.make_client(handle) as client:
            self.assertEqual(client.list_models()["data"][0]["id"], "chosen-model")
            result = client.create_video({"model": "chosen-model", "prompt": "test"}, idempotency_key="persisted-1")
            self.assertEqual(client.get_video(result["request_id"])["status"], "done")
            self.assertEqual(client.download_video(result["request_id"]), b"video")
        self.assertEqual([r.url.path for r in requests], [
            "/v1/models", "/v1/videos/generations", "/v1/videos/job-1", "/v1/videos/job-1/content",
        ])
        self.assertTrue(all(r.headers["authorization"] == "Bearer fake-token" for r in requests))

    def test_timeout_does_not_repeat_billable_post(self):
        requests = []

        def handle(request):
            requests.append(request)
            raise httpx.ReadTimeout("fake-token must not be exposed")

        with self.make_client(handle) as client, self.assertRaises(neironych_sdk.SubmissionUnknown) as caught:
            client.create_video({"model": "chosen-model"}, idempotency_key="safe-key-1")
        self.assertEqual(caught.exception.idempotency_key, "safe-key-1")
        self.assertNotIn("fake-token", str(caught.exception))
        self.assertEqual(len(requests), 1)

    def test_redirect_is_not_followed_and_error_does_not_include_body(self):
        requests = []

        def handle(request):
            requests.append(request)
            return httpx.Response(307, headers={"Location": "https://other.example.test", "X-Request-Id": "trace-1"},
                                  content=b"private message")

        with self.make_client(handle) as client, self.assertRaises(neironych_sdk.APIError) as caught:
            client.list_models()
        self.assertEqual(caught.exception.status, 307)
        self.assertEqual(caught.exception.request_id, "trace-1")
        self.assertNotIn("private message", str(caught.exception))
        self.assertEqual(len(requests), 1)

    def test_validation_never_calls_transport(self):
        with self.assertRaises(ValueError):
            neironych_sdk.Client("http://api.example.test", "fake-token")
        with self.make_client(lambda _: self.fail("unexpected request")) as client:
            with self.assertRaises(ValueError):
                client.get_video("../private")
            with self.assertRaises(ValueError):
                client.create_video({"model": "chosen-model"}, idempotency_key="")

    def test_submit_with_malformed_success_is_ambiguous(self):
        with self.make_client(lambda _: httpx.Response(202, json={})) as client:
            with self.assertRaises(neironych_sdk.SubmissionUnknown):
                client.create_video({"model": "chosen-model"}, idempotency_key="stable-1")

    def test_status_402_metadata_is_safe(self):
        with self.make_client(lambda _: httpx.Response(
            402, json={"error": {"code": "insufficient_balance", "message": "raw private message"}},
            headers={"Retry-After": "30"},
        )) as client:
            with self.assertRaises(neironych_sdk.APIError) as caught:
                client.create_video({"model": "chosen-model"}, idempotency_key="valid-key-1")
        self.assertEqual(caught.exception.code, "insufficient_balance")
        self.assertEqual(caught.exception.retry_after_seconds, 30)
        self.assertNotIn("raw private", str(caught.exception))

    def test_async_transport_parity_and_timeout(self):
        async def run():
            calls = []

            def handle(request):
                calls.append(request)
                if request.method == "POST":
                    raise httpx.ReadTimeout("fake-token")
                return httpx.Response(200, json={"request_id": "job-1", "status": "pending"})

            async with neironych_sdk.AsyncClient(
                "https://api.example.test", "fake-token", transport=httpx.MockTransport(handle),
            ) as client:
                self.assertEqual((await client.get_video("job-1"))["status"], "pending")
                with self.assertRaises(neironych_sdk.SubmissionUnknown):
                    await client.create_video({"model": "chosen-model"}, idempotency_key="stable-1")
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[-1].headers["idempotency-key"], "stable-1")

        asyncio.run(run())
