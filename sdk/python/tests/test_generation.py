import unittest

import httpx
from neironych_sdk import AsyncClient, Client, SubmissionUnknown

CASES = (
    ("chat_completions", "chat/completions", "choices"),
    ("create_response", "responses", "output"),
    ("create_image", "images/generations", "data"),
    ("edit_image", "images/edits", "data"),
)


class GenerationTest(unittest.IsolatedAsyncioTestCase):
    async def test_sync_and_async_generation(self):
        for method, route, field in CASES:
            calls = []

            def handler(request, calls=calls, route=route, field=field):
                calls.append(request)
                self.assertEqual(request.method, "POST")
                self.assertEqual(request.url.path, "/v1/" + route)
                self.assertEqual(request.headers["Idempotency-Key"], "persisted-operation")
                return httpx.Response(200, json={field: []})

            transport = httpx.MockTransport(handler)
            with Client("https://example.invalid", "fixture-key", transport=transport) as client:
                self.assertEqual(getattr(client, method)(
                    {"model": "fixture"}, idempotency_key="persisted-operation",
                ), {field: []})
            async with AsyncClient("https://example.invalid", "fixture-key", transport=transport) as client:
                self.assertEqual(await getattr(client, method)(
                    {"model": "fixture"}, idempotency_key="persisted-operation",
                ), {field: []})
            self.assertEqual(len(calls), 2)

    def test_bad_image_response_is_unknown_and_stream_is_not_sent(self):
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(200, json={"unexpected": True})

        with Client("https://example.invalid", "fixture-key", transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(ValueError):
                client.create_response({"model": "fixture", "stream": True}, idempotency_key="persisted-operation")
            with self.assertRaises(SubmissionUnknown) as caught:
                client.create_image({"model": "fixture"}, idempotency_key="persisted-operation")
        self.assertEqual(caught.exception.idempotency_key, "persisted-operation")
        self.assertEqual(len(calls), 1)

    async def test_video_wait_reuses_acceptance_id_and_stops_on_terminal_failure(self):
        calls = []

        def handler(request):
            calls.append(request)
            if len(calls) % 2:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json={"request_id": "job-test", "status": "failed"})

        transport = httpx.MockTransport(handler)
        with Client("https://example.invalid", "fixture-key", transport=transport) as client:
            self.assertEqual(client.wait_video("job-test", deadline=1, interval=.001)["status"], "failed")
        async with AsyncClient("https://example.invalid", "fixture-key", transport=transport) as client:
            result = await client.wait_video("job-test", deadline=1, interval=.001)
            self.assertEqual(result["status"], "failed")
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(r.method == "GET" and r.url.path == "/v1/videos/job-test" for r in calls))

    async def test_sse_streams_incrementally_and_preserves_original_key_on_partial_error(self):
        chunks = ['data: {"message":"пр'.encode(), 'ивет"}\r\n\r\n'.encode(), b'data: [DONE]\n\n']

        class SyncBody(httpx.SyncByteStream):
            def __iter__(self):
                yield from chunks

        class AsyncBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                for part in chunks[:2]:
                    yield part

        def handler(request):
            self.assertEqual(request.headers["Idempotency-Key"], "persisted-operation")
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                                  stream=SyncBody() if called[0] == 0 else AsyncBody())

        called = [0]
        transport = httpx.MockTransport(handler)
        with Client("https://example.invalid", "fixture-key", transport=transport) as client:
            stream = client.stream_chat_completions({"model": "fixture"}, idempotency_key="persisted-operation")
            self.assertEqual(list(stream), [{"message": "привет"}])
        called[0] = 1
        async with AsyncClient("https://example.invalid", "fixture-key", transport=transport) as client:
            stream = client.stream_chat_completions({"model": "fixture"}, idempotency_key="persisted-operation")
            self.assertEqual(await anext(stream), {"message": "привет"})
            with self.assertRaises(SubmissionUnknown) as caught:
                await anext(stream)
            self.assertEqual(caught.exception.idempotency_key, "persisted-operation")

    def test_account_gets_preserve_decimal_strings(self):
        def handler(request):
            self.assertEqual(request.method, "GET")
            self.assertNotIn("Idempotency-Key", request.headers)
            return httpx.Response(200, json=({"balance_rub": "10.50"} if request.url.path == "/v1/balance"
                                            else [{"price_rub": "2.50"}]))

        with Client("https://example.invalid", "fixture-key", transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(client.get_balance(), {"balance_rub": "10.50"})
            self.assertEqual(client.list_my_pricing(), [{"price_rub": "2.50"}])

    def test_multipart_and_media_ticket_never_forward_credentials_to_storage(self):
        requests = []

        def handler(request):
            requests.append(request)
            self.assertEqual(request.url.host, "example.invalid")
            if request.url.path == "/v1/images/edits":
                self.assertIn("multipart/form-data; boundary=", request.headers["Content-Type"])
                self.assertEqual(request.content.count(b'name="image[]"'), 2)
                self.assertEqual(request.headers["Idempotency-Key"], "persisted-operation")
                return httpx.Response(200, json={"data": []})
            self.assertEqual(request.url.path, "/v1/media/uploads")
            self.assertNotIn("Idempotency-Key", request.headers)
            return httpx.Response(201, json={
                "upload_url": "https://storage.example.invalid/put",
                "media_url": "https://storage.example.invalid/get",
                "upload_expires_at": "2026-01-01",
                "expires_at": "2026-01-08",
            })

        with Client("https://example.invalid", "fixture-key", transport=httpx.MockTransport(handler)) as client:
            self.assertEqual(client.edit_image_files(
                {"model": "fixture", "prompt": "edit"}, [
                    ("test.png", b"fixture", "image/png"), ("test-2.png", b"fixture-2", "image/png"),
                ], idempotency_key="persisted-operation",
            ), {"data": []})
            ticket = client.create_media_upload({
                "model": "fixture", "type": "image", "content_type": "image/png", "size_bytes": 7,
            })
            self.assertEqual(ticket["upload_url"], "https://storage.example.invalid/put")
        self.assertEqual(len(requests), 2)
