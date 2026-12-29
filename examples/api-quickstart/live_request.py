"""Neuronych API request example. POST requires --allow-paid and a saved key."""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from quickstart import DEFAULT_ORIGIN, NoRedirect

PAID_ROUTES = {
    "text": ("/v1/chat/completions", 200),
    "image": ("/v1/images/generations", 200),
    "edit": ("/v1/images/edits", 200),
    "video": ("/v1/videos/generations", 202),
}
PUBLIC_ID = re.compile(r"[A-Za-z0-9._:-]{8,160}")


def build_request(args, env):
    base = env.get("NEURONYCH_API_BASE", DEFAULT_ORIGIN)
    parsed = urlsplit(base)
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
    if args.command in PAID_ROUTES and not args.allow_paid:
        raise ValueError("POST can incur charges; pass --allow-paid explicitly.")
    key = env.get("NEURONYCH_API_KEY", "")
    if not key or not re.fullmatch(r"[!-~]+", key):
        raise ValueError("Set NEURONYCH_API_KEY in the process environment.")
    headers = {"Authorization": "Bearer " + key, "Accept": "application/json"}
    if args.command == "status":
        if not args.request_id or not PUBLIC_ID.fullmatch(args.request_id):
            raise ValueError("Pass the original sanitized --request-id from HTTP 202.")
        path, expected, data, method = "/v1/videos/" + args.request_id, 200, None, "GET"
    else:
        if not args.key or not PUBLIC_ID.fullmatch(args.key) or args.body is None:
            raise ValueError("Pass the saved --key (8–160 characters) and --body file.")
        path, expected = PAID_ROUTES[args.command]
        data = args.body.read_bytes()
        if not isinstance(json.loads(data), dict):
            raise ValueError("The request body file must contain one JSON object.")
        headers.update({"Idempotency-Key": args.key, "Content-Type": "application/json"})
        method = "POST"
    return Request(base.rstrip("/") + path, data=data, headers=headers, method=method), expected


def run(argv=None, env=None, transport=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=(*PAID_ROUTES, "status"))
    parser.add_argument("--allow-paid", action="store_true")
    parser.add_argument("--key", help="Previously saved idempotency key (not the API key).")
    parser.add_argument("--body", type=Path, help="Previously saved JSON payload file.")
    parser.add_argument("--request-id", help="Your original video request_id.")
    args = parser.parse_args(argv)
    try:
        request, expected = build_request(args, os.environ if env is None else env)
        if transport is None:
            transport = build_opener(NoRedirect()).open
        with transport(request, timeout=120) as response:
            if response.status != expected:
                print(f"Unexpected HTTP status: {response.status}. Do not retry POST.", file=sys.stderr)
                return 1
            request_id = response.headers.get("X-Request-Id", "")
            if PUBLIC_ID.fullmatch(request_id):
                print(f"Request ID: {request_id}", file=sys.stderr)
            print(json.dumps(json.load(response), ensure_ascii=False))
    except HTTPError as exc:
        request_id = exc.headers.get("X-Request-Id", "")
        reference = f" Request ID: {request_id}." if PUBLIC_ID.fullmatch(request_id) else ""
        print(f"HTTP {exc.code}.{reference} Inspect status before retrying.", file=sys.stderr)
        return 1
    except (OSError, URLError, ValueError) as exc:
        message = str(exc) if type(exc) is ValueError else "I/O failed or the response was lost."
        print(message + " Do not retry POST with a new key.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
