# Contract and error recipes / Контракты и ошибки

The examples are illustrative, not a model entitlement or price list.
Сверяйте ID с /v1/models и параметры конкретной модели со справочником.

| Operation | Authentication | Contract |
|---|---|---|
| Catalog | None | GET /v1/models → object with data[].id |
| Text example | Bearer | POST /v1/chat/completions, messages, non-streaming; choices[0].message.content |
| Image | Bearer | POST /v1/images/generations; prompt, one output, b64_json |
| Image editing | Bearer | POST /v1/images/edits; JSON images[].image_url for models that accept it |
| Video | Bearer | POST /v1/videos/generations → 202; save request_id, poll GET /v1/videos/{id}; download same-origin /content after done |

Responses and Messages are separate contracts; do not send a Chat Completions
payload to them or silently swap a model. Consult the public reference for SSE,
model-specific fields and multipart edits. See [/price](https://api.xn--e1aikcel5c5a.online/price)
and the cabinet for tariffs and your own balance. No admin balance endpoints are used.

- 401/403: check your API key/access; do not log the key. Проверьте ключ и права.
- 402: check the balance before taking another billable action. Проверьте баланс.
- 422: correct the model-specific payload before retrying. Проверьте параметры.
- 429: honor Retry-After; retry only safe, read-only status polling automatically.
- Timeout/5xx on POST: outcome may be unknown. Persist the original body and
  Idempotency-Key before submitting. Do not retry with a new key. Use the original
  request ID for status/support where available. Не повторяйте с новым ключом.
- Video failed/expired: terminal. Pending: read-only polling with a finite local
  deadline and backoff. A local timeout is not remote failure or cancellation.
- Only send Authorization to the API origin. Do not share signed media URLs,
  prompts, keys, or full response dumps in support reports.
