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
python3 quickstart.py edit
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

## Contract coverage

See [contract and error recipes](CONTRACT.md). The exported examples contain
no executable billable operation: all POST payloads are printed to stdout only.
The anonymous list command is the only mode that contacts the network.
