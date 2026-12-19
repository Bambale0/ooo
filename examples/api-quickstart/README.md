# Neuronych API: first requests

[Русская версия](README.ru.md) · [API reference](https://api.xn--e1aikcel5c5a.online/docs?lang=en) · [Account and API keys](https://api.xn--e1aikcel5c5a.online/cabinet)

Python 3.10+; no packages or API key needed. The model lookup below is a
**free, read-only** request to the public model catalog:

```sh
python3 quickstart.py models
```

Equivalent curl:

```sh
curl --fail-with-body --max-time 15 https://api.xn--e1aikcel5c5a.online/v1/models
```

Set `NEURONYCH_API_BASE` to an HTTPS origin (without `/v1`) to target a
different instance. The catalog can be empty. Check it before choosing the
exact model ID; a model named in an example is not necessarily active.
Consult the model's API reference for supported parameters and modes.

## Offline examples

The next commands print sample request and response JSON. They do **not** make
any request, generate media or spend balance:

```sh
python3 quickstart.py text
python3 quickstart.py image
python3 quickstart.py video
python3 -m unittest -v
```

| Example | Request | Result |
| --- | --- | --- |
| Text | `POST /v1/chat/completions` | Read `choices[0].message.content` in the non-streaming response. |
| Image | `POST /v1/images/generations` | Read `data[0].b64_json`; decode it to bytes. |
| Video | `POST /v1/videos/generations` | HTTP 202 acknowledges the request; save `request_id`. Poll `GET /v1/videos/{request_id}` every 10–15 seconds with a local deadline, then fetch `GET /v1/videos/{request_id}/content` when `done`. |

For a real generation, first check pricing and obtain an API key in your
account. Put it in the server-side `Authorization: Bearer <API_KEY>` header.
Persist a fresh `Idempotency-Key` (8–160 characters) and the original body
before sending each distinct generation. Do not retry an uncertain POST with
a new key; recover the status of the original request first. Reuse an existing
key only with the same body. For video, `failed` and `expired` are terminal;
a local polling timeout is not a terminal server status. Authenticate downloads
only to the same API origin, not to an arbitrary returned link.

For support, save the request ID where available. Never share keys, customer
prompts or signed media links. See the [API reference](https://api.xn--e1aikcel5c5a.online/docs?lang=en)
for parameters, status recovery and error codes.

## Opt-in live requests

The live examples use Python 3.10+, Node.js 24+ (native TypeScript), or Bash
with curl 7.84+. They never send generation requests without `--allow-paid`.
Check [prices](https://api.xn--e1aikcel5c5a.online/price) and choose an enabled
model before opting in. Do not copy your key into a source file.

```sh
read -rs -p 'Neuronych API key: ' NEURONYCH_API_KEY; printf '\n'
export NEURONYCH_API_KEY
python3 quickstart.py text | python3 -c 'import json, sys; print(json.dumps(json.load(sys.stdin)["request"]["body"]))' > text.request.json
REQUEST_KEY="$(python3 -c 'import uuid; print(uuid.uuid4())')"
```

Save the original JSON and idempotency key before sending. Run **only one** of
the following alternatives to make a billable text request:

```sh
python3 live_request.py text --allow-paid --key "$REQUEST_KEY" --body text.request.json
node live_request.ts text --allow-paid "$REQUEST_KEY" text.request.json
bash live_request.sh text --allow-paid "$REQUEST_KEY" text.request.json
```

For `image`, replace `text` in the fixture-generation command and use
`image.request.json` with that operation. For JSON image `edit`, use the
[image edits contract](https://api.xn--e1aikcel5c5a.online/docs?lang=en#images)
to make your own `edit.request.json`. These examples do not build multipart
uploads. On a distinct operation, generate a fresh key; for recovery after a
lost response, only reuse the original key with exactly the original body.

For video, use the `video` fixture and operation, and save the `request_id`
from the HTTP 202 response. While pending, retry **only** the read-only status
request every 10–15 seconds until your waiting deadline, honoring any
`Retry-After` delay. For example:

```sh
bash live_request.sh status "$VIDEO_REQUEST_ID"
# Only after status is "done":
bash live_request.sh content "$VIDEO_REQUEST_ID" > result.partial.mp4 && mv result.partial.mp4 result.mp4
```

`401`: verify the key. `402`: check the account balance. `422`: verify the
model and payload. `429`: respect `Retry-After`. Timeout or `5xx` after a
POST: the result might be unknown; do not generate a new key and resubmit.

### Verify with mocks (no key, no cost)

```sh
python3 -m unittest -v
node --test test_live_request.ts
bash test_live_request.sh
```
