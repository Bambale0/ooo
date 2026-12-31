# NB2 private multipart edit receipt v1 (restricted opt-in; disabled by default)

This draft is not model availability or a live provider smoke. `PRIVATE_EDIT_RECEIPT_ENABLED=false` by default; review local durable media volume and enable only in an authorized staging deployment. Stored image readback currently supports `MEDIA_STORAGE_BACKEND=local`, not S3; fail before admission on unsupported backend. Existing requests and other models retain their existing contract, including NB2.1. No input files or prompt are persisted in the receipt.

## Submit exactly once

Authenticated partner `POST /v1/images/edits`, multipart, `X-Private-Edit-Receipt: v1`, same canonical UUID (v4 or v5) in `Idempotency-Key` and `X-Client-Request-Id`. Optional existing `X-Submission-Receipt: v1` provides the durable no-acceptance fence if upstream capacity was refused before admission. Exact fields: model `nano-banana-2`, prompt, integer n=1, resolution 1k/1K, aspect_ratio 1:1, response_format b64_json. Files 1–3, each named `image[]`, ordered including duplicates. All existing decoder safety and transport budgets apply; no new model output/re-encoding or arbitrary file-size rule. Header stays local, not forwarded upstream. Successful initial response contains the original b64 bytes only, after stored asset and charge settlement. Ambiguous or unbilled result must not trigger retry/fallback. Duplicate same key/version is 409, changed body/order/bytes/version conflicts 409; no second supplier dispatch; legacy accepted key cannot become a private opt-in key.

Fingerprint:

```python
import hashlib, json
h = hashlib.sha256()
for field, filename, mime, original_bytes in ordered_parts:
    descriptor = json.dumps([field, filename, mime, len(original_bytes), hashlib.sha256(original_bytes).hexdigest()]).encode()
    h.update(len(descriptor).to_bytes(8, "big") + descriptor)
body_json = json.dumps(body, sort_keys=True, separators=(",", ":"))
fingerprint = hashlib.sha256(("images/edits\n" + body_json + h.hexdigest() + "\nprivate-edit-receipt:v1").encode()).hexdigest()
```

Persist the UUID, version/fingerprint and status locally before transport. No raw image hashes, file descriptors, supplier URL or prompt returned by receipt. Provider storage namespace includes generation ID + original result SHA; existing MediaAsset unique generation and partner scope, no new migration.

## Read-only recovery

`GET /api/v1/generations/by-client-request-id/{uuid}/private-edit-receipt` with the original partner API key. Strict own partner + original key + exact stored UUID/idempotency + mode/model/version required. Other partner, key, legacy generation or malformed/unknown ID returns 404. Same endpoint accessible for own already accepted records even when new admission flag is OFF.

Response:

```json
{"generation_id":"<opaque>","client_request_id":"<uuid>","idempotency_key":"<uuid>","protocol":"images/edits","model":"nano-banana-2","request_fingerprint":"<sha256>","status":"completed","result":{"content_path":"/api/v1/media/<opaque>/content","sha256":"<sha256>","size_bytes":1024,"mime":"image/png"}}
```

`completed` only after known charged result, exact stored MediaAsset and existing byte length; GET content with same partner auth returns original bytes only after SHA/length verification, no public signed share, no redirects. Result is null for all other statuses. `failed` means confirmed customer not_chargeable terminal; `reconciliation_required` is not a failure or reason to release/submit again. `queued/submitting/processing/running` are pending. 404/missing/corruption/expired storage or ambiguous network never authorizes a second paid request. The stored media follows existing retention policy (default 24 hours), not encrypted native replay TTL; once unavailable, preserve request identity and review manually. Never POST to recover private result. No unauthenticated share URLs via generic status/webhook/video routes; own protected content only.

SDK draft will use opt-in existing multipart and exact GET contract; no package publication until explicitly reviewed. User supplies original image files; do not generate or read unrelated media for tests.
