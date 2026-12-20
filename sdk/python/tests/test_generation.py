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
