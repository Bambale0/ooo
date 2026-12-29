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

Paid submissions are sent once, never auto-retried and never redirected.
Persist the exact payload and operation key before submitting. If the result
is uncertain, reuse the same key and payload rather than creating a new paid
request. The default HTTPX timeout is 30 seconds per I/O phase, not a workflow
deadline. Direct downloads buffer bytes; use a streaming HTTP consumer for
large videos. `APIError` exposes safe error metadata, not raw response bodies.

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


Use `get_balance()` and `list_my_pricing()` for account-specific read-only
prices and balance; money values remain decimal strings. For local reference
images, pass form strings and a list of (filename, bytes, MIME Type) tuples to
`edit_image_files`. It submits repeated `image[]` parts using one caller key.
For an upload ticket, `create_media_upload` submits JSON metadata and returns
the published signed URLs and expiration times. It does not PUT bytes or
contact the storage host. Use a separate unsigned HTTP client for the exact
signed PUT, with no Neironych API key and redirects disabled. Never log URLs.
