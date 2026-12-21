"""Public Neuronych API quickstart. Only the models command uses the network."""
import argparse
import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT_ORIGIN = "https://api.xn--e1aikcel5c5a.online"
DEMO_ID = "00000000-0000-4000-8000-000000000001"
MODEL_ID = re.compile(r"[A-Za-z0-9._:-]{1,160}")
MAX_CATALOG_BYTES = 2 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def list_models(origin):
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("NEURONYCH_API_BASE must be an HTTPS origin without /v1.")
    request = Request(
        origin.rstrip("/") + "/v1/models",
        method="GET",
        headers={"Accept": "application/json"},
    )
    with build_opener(NoRedirect()).open(request, timeout=15) as result:
        body = result.read(MAX_CATALOG_BYTES + 1)
    if len(body) > MAX_CATALOG_BYTES:
        raise ValueError("Model list exceeds the example's response limit.")
    catalog = json.loads(body)
    if not isinstance(catalog, dict) or not isinstance(catalog.get("data"), list):
        raise ValueError("Unexpected model catalog response.")
    ids = []
    for entry in catalog["data"]:
        model = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(model, str) or not MODEL_ID.fullmatch(model):
            raise ValueError("Invalid model ID in catalog.")
        ids.append(model)
    return ids


def demo(kind, model):
    if kind == "text":
        path = "/v1/chat/completions"
        body = {
            "model": model or "gpt-6-astra",
            "messages": [{"role": "user", "content": "Say hello."}],
            "stream": False,
        }
        response = {"choices": [{"message": {"role": "assistant", "content": "Hello!"}}]}
    elif kind in ("image", "edit"):
        path = "/v1/images/edits" if kind == "edit" else "/v1/images/generations"
        body = {
            "model": model or "gpt-image-2",
            "prompt": "A pearl-white mug on a wooden table.",
            "n": 1,
            "response_format": "b64_json",
        }
        if kind == "edit":
            body["images"] = [{"image_url": "https://example.invalid/reference.png"}]
        response = {"data": [{"b64_json": "<base64-encoded-image>"}]}
    else:
        path = "/v1/videos/generations"
        body = {
            "model": model or "seedance-2.5",
            "prompt": "A camera slowly moves towards a lighthouse.",
            "duration": 4,
            "resolution": "480p",
            "aspect_ratio": "9:16",
        }
        response = {"request_id": DEMO_ID, "status": "pending"}
    report = {
        "mode": "offline",
        "request": {
            "method": "POST",
            "path": path,
            "headers": {
                "Authorization": "Bearer <API_KEY>",
                "Content-Type": "application/json",
                "Idempotency-Key": "<unique-key-for-this-request>",
            },
            "body": body,
        },
        "response_status": 202 if kind == "video" else 200,
        "response": response,
    }
    if kind == "video":
        status_path = "/v1/videos/" + DEMO_ID
        content_path = status_path + "/content"
        report["poll"] = [
            {"method": "GET", "path": status_path, "response": response},
            {
                "method": "GET",
                "path": status_path,
                "response": {
                    "status": "done",
                    "request_id": DEMO_ID,
                    "video": {"authenticated_url": DEFAULT_ORIGIN + content_path},
                },
            },
        ]
        report["download"] = {"method": "GET", "path": content_path}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("models", "text", "image", "edit", "video"))
    parser.add_argument("--model", help="Model ID override in an offline example.")
    args = parser.parse_args()
    if args.model is not None and (args.command == "models" or not MODEL_ID.fullmatch(args.model)):
        parser.error("--model requires a valid model ID and an offline example.")
    try:
        if args.command == "models":
            result = list_models(os.environ.get("NEURONYCH_API_BASE", DEFAULT_ORIGIN))
        else:
            result = demo(args.command, args.model)
    except HTTPError as exc:
        print(f"Model catalog request failed (HTTP {exc.code}).", file=sys.stderr)
        return 1
    except (URLError, TimeoutError, ValueError):
        print(
            "Cannot read model catalog: check the HTTPS origin and network.",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
