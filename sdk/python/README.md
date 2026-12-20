# Neironych Python SDK (source preview)

This first slice is not published to PyPI; the distribution name is provisional.
Python 3.12+; install locally with `python -m pip install .` from this directory.
`python -m unittest discover -s tests` runs offline against an in-process HTTP mock
and creates no production requests. Never put keys in source code or browser bundles.

The free catalog read uses the configured bare HTTPS origin (without `/v1`):

```python
import os

from neironych_sdk import Client

with Client(os.environ["NEIRONYCH_API_ORIGIN"], os.environ["NEIRONYCH_API_KEY"]) as api:
    print([model["id"] for model in api.list_models()["data"]])
```

| Method | Public endpoint | Semantics |
| --- | --- | --- |
| `list_models()` | GET /v1/models | Public catalog; no generation |
| `create_video(payload, idempotency_key=...)` | POST /v1/videos/generations | Potentially billable; sends caller-selected model and a stable, pre-persisted key once |
| `get_video(request_id)` | GET /v1/videos/{request_id} | Check one job; pending, done, failed, or expired |
| `download_video(request_id)` | GET /v1/videos/{request_id}/content | Authenticated same-origin content as bytes; buffers the response |

`AsyncClient` uses the same methods with `async with` and `await`. Responses
are the original public JSON objects so optional fields are not discarded.
Rates and supported models remain API decisions. Do not print prompts or
private result URLs into routine logs.

There are no automatic retries or redirects. Persist the idempotency key and
the exact payload **before** submit; keep them after network failure, cancellation
or an uncertain 5xx. `SubmissionUnknown` exposes the original key but does not
retry it. If you choose to resend the same logical operation, use the same key
and the exact same payload, never a new key just because a response was lost.
The default HTTPX timeout is 30 seconds per I/O phase, not a workflow deadline.
Implement a bounded polling interval/deadline in the application, and stop on
failed or expired rather than resubmitting. For large videos use the documented
authenticated endpoint with a streaming HTTP consumer instead of buffering.

`APIError` exposes HTTP status, safe-format error code, request ID when known,
and numeric `Retry-After` seconds where present. It does not expose the raw error
body. Uploads, streaming, text/image methods, a polling helper, TypeScript, n8n
and registry release are not part of this source preview.

### Text and image JSON endpoints

Both clients expose `chat_completions`, `create_response`, `create_image` and
`edit_image`. Pass the public API payload and an explicit persisted
`idempotency_key` to each method, as for video. These are non-streaming JSON
methods; image edits use HTTPS image references rather than multipart upload.
Pick an enabled model that supports the exact endpoint. Do not retry an uncertain
submission with a new key. Calls to these endpoints can incur charges.

For accepted video requests, `wait_video(request_id, deadline=600, interval=1)`
uses only GET, with bounded backoff and jitter; 429 honors Retry-After within the
deadline. The same method is awaitable on the asynchronous client. It returns
the terminal status (including failed/expired). Download only after `done`.
A timeout ends polling; continue later using the accepted request ID.

Use `stream_chat_completions` and `stream_response` as iterators (async
iterators on `AsyncClient`). Close the iterator if you stop early. Missing
terminal events or transport failures preserve the original operation key
in `SubmissionUnknown`; the SDK never resends the paid POST.
