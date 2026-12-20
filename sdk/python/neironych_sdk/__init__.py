"""Small synchronous and asynchronous client for the public Neironych API."""

import asyncio
import json
import math
import random
import re
from collections.abc import AsyncIterator, Iterator, Mapping
from time import monotonic, sleep
from typing import Self
from urllib.parse import urlsplit

import httpx

__all__ = ["APIError", "AsyncClient", "Client", "ProtocolError", "SubmissionUnknown", "TransportError"]

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_KEY = re.compile(r"[!-~]{8,160}")
_ERROR_CODE = re.compile(r"[a-z][a-z0-9_]{0,79}")


class APIError(Exception):
    """The API returned a non-success status. Response bodies are not kept."""

    def __init__(
        self, status: int, code: str | None, request_id: str | None, retry_after_seconds: int | None,
    ) -> None:
        self.status = status
        self.code = code
        self.request_id = request_id
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"API request returned HTTP {status}")


class ProtocolError(Exception):
    """The API did not return the expected public response shape."""


class TransportError(Exception):
    """The SDK could not finish an HTTP request."""


class SubmissionUnknown(TransportError):
    """The submit outcome is unknown. Never replace the idempotency key on retry."""

    def __init__(self, idempotency_key: str) -> None:
        self.idempotency_key = idempotency_key
        super().__init__("Submission outcome unknown; keep the original idempotency key and payload")


def _options(origin: str, api_key: str, timeout: float) -> dict:
    parts = urlsplit(origin)
    if (
        parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/")
        or parts.username is not None or parts.password is not None or parts.query or parts.fragment
        or any(ord(char) <= 32 or ord(char) >= 127 for char in origin)
    ):
        raise ValueError("base_url must be a bare HTTPS API origin")
    if not api_key or any(ord(char) <= 32 or ord(char) >= 127 for char in api_key):
        raise ValueError("api_key must be nonempty visible ASCII without spaces")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    return {
        "base_url": origin,
        "headers": {"Authorization": f"Bearer {api_key}"},
        "timeout": timeout,
        "follow_redirects": False,
        "trust_env": False,
    }


def _video_path(request_id: str, suffix: str = "") -> str:
    if _IDENTIFIER.fullmatch(request_id) is None:
        raise ValueError("invalid video request ID")
    return f"/v1/videos/{request_id}{suffix}"


def _submit_args(payload: Mapping[str, object], idempotency_key: str) -> dict:
    if _KEY.fullmatch(idempotency_key) is None:
        raise ValueError("idempotency_key must contain 8–160 visible ASCII characters")
    model = payload.get("model")
    if not isinstance(model, str) or not model:
        raise ValueError("select a model explicitly")
    return {"json": dict(payload), "headers": {"Idempotency-Key": idempotency_key}}


def _error(response: httpx.Response) -> APIError:
    code = None
    try:
        body = response.json()
        if isinstance(body, dict):
            error = body.get("error")
            candidate = (error.get("code") or error.get("type")) if isinstance(error, dict) else body.get("detail")
            if isinstance(candidate, str) and _ERROR_CODE.fullmatch(candidate):
                code = candidate
    except ValueError:
        pass
    request_id = response.headers.get("X-Request-Id", "")
    retry_after = response.headers.get("Retry-After", "")
    return APIError(
        response.status_code,
        code,
        request_id if _IDENTIFIER.fullmatch(request_id) else None,
        int(retry_after) if retry_after.isascii() and retry_after.isdigit() and len(retry_after) <= 9 else None,
    )


def _result(
    response: httpx.Response, *, raw: bool, submit_key: str | None, expected_video_id: str | None,
    response_field: str | None,
) -> dict | list[dict] | bytes:
    if not response.is_success:
        raise _error(response)
    if raw:
        return response.content
    try:
        body = response.json()
    except ValueError:
        body = None
    if response_field == "personal-pricing" and isinstance(body, list) and all(isinstance(r, dict) for r in body):
        return body
    if isinstance(body, dict):
        if response_field == "upload_url":
            if all(isinstance(body.get(field), str) for field in (
                "upload_url", "media_url", "upload_expires_at", "expires_at",
            )) and all(body[field].startswith("https://") for field in ("upload_url", "media_url")):
                return body
        elif response_field is not None:
            if isinstance(body.get(response_field), (str if response_field == "balance_rub" else list)):
                return body
        elif submit_key is not None:
            request_id = body.get("request_id")
            if isinstance(request_id, str) and _IDENTIFIER.fullmatch(request_id):
                return body
        elif expected_video_id is not None:
            if body.get("request_id") == expected_video_id and isinstance(body.get("status"), str):
                return body
        elif body.get("object") == "list" and isinstance(body.get("data"), list):
            return body
    if submit_key is not None:
        raise SubmissionUnknown(submit_key)
    raise ProtocolError("Unexpected API response shape")


def _poll_limits(deadline: float, interval: float) -> None:
    if not all(math.isfinite(value) and value > 0 for value in (deadline, interval)):
        raise ValueError("poll deadline and interval must be positive and finite")


def _poll_delay(interval: float, attempt: int, retry_after: int | None) -> float:
    return max(retry_after or 0, min(interval * 2 ** min(attempt, 6), 15) * random.uniform(0.8, 1.2))


class _Events:
    def __init__(self, path: str) -> None:
        self.buffer = b""
        self.data: list[bytes] = []
        self.pending = 0
        self.done = False
        self.path = path

    def feed(self, chunk: bytes) -> Iterator[dict]:
        self.buffer += chunk
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            line = line.removesuffix(b"\r")
            self.pending += len(line) + 1
            if self.pending > 1_048_576:
                raise ValueError("stream event too large")
            if line.startswith(b"data:"):
                self.data.append(line[5:].removeprefix(b" "))
            elif not line:
                data = b"\n".join(self.data)
                self.data = []
                self.pending = 0
                if not data:
                    continue
                if data == b"[DONE]" and self.path == "/v1/chat/completions":
                    self.done = True
                    return
                value = json.loads(data)
                if not isinstance(value, dict) or value.get("error") or value.get("type") == "response.failed":
                    raise ValueError("stream error")
                if self.path == "/v1/responses" and value.get("type") in {"response.completed", "response.incomplete"}:
                    self.done = True
                yield value
                if self.done:
                    return
        if len(self.buffer) + self.pending > 1_048_576:
            raise ValueError("stream event too large")


class Client:
    """One HTTP request per call; never retries or follows redirects."""

    def __init__(
        self, base_url: str, api_key: str, *, timeout: float = 30, transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(transport=transport, **_options(base_url, api_key, timeout))

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _request(
        self, method: str, path: str, *, raw: bool = False,
        submit_key: str | None = None, expected_video_id: str | None = None,
        response_field: str | None = None, **kwargs,
    ):
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.RequestError:
            if submit_key is not None:
                raise SubmissionUnknown(submit_key) from None
            raise TransportError("API request did not complete") from None
        return _result(
            response, raw=raw, submit_key=submit_key, expected_video_id=expected_video_id,
            response_field=response_field,
        )

    def list_models(self) -> dict:
        return self._request("GET", "/v1/models")

    def _generate_json(self, path: str, field: str, payload: Mapping[str, object], key: str) -> dict:
        if payload.get("stream", False) is not False:
            raise ValueError("this method accepts non-streaming JSON only")
        return self._request(
            "POST", path, submit_key=key, response_field=field, **_submit_args(payload, key),
        )

    def chat_completions(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return self._generate_json("/v1/chat/completions", "choices", payload, idempotency_key)

    def create_response(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return self._generate_json("/v1/responses", "output", payload, idempotency_key)

    def create_image(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return self._generate_json("/v1/images/generations", "data", payload, idempotency_key)

    def edit_image(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return self._generate_json("/v1/images/edits", "data", payload, idempotency_key)

    def _stream_json(self, path: str, payload: Mapping[str, object], key: str) -> Iterator[dict]:
        options = _submit_args({**payload, "stream": True}, key)
        events = _Events(path)
        try:
            with self._http.stream("POST", path, **options) as response:
                if not response.is_success:
                    response.read()
                    raise _error(response)
                if response.headers.get("content-type", "").split(";", 1)[0].strip() != "text/event-stream":
                    raise SubmissionUnknown(key)
                for chunk in response.iter_bytes():
                    yield from events.feed(chunk)
                    if events.done:
                        return
        except (httpx.RequestError, ValueError):
            raise SubmissionUnknown(key) from None
        raise SubmissionUnknown(key)

    def stream_chat_completions(
        self, payload: Mapping[str, object], *, idempotency_key: str,
    ) -> Iterator[dict]:
        return self._stream_json("/v1/chat/completions", payload, idempotency_key)

    def stream_response(self, payload: Mapping[str, object], *, idempotency_key: str) -> Iterator[dict]:
        return self._stream_json("/v1/responses", payload, idempotency_key)

    def get_balance(self) -> dict:
        return self._request("GET", "/v1/balance", response_field="balance_rub")

    def list_my_pricing(self) -> list[dict]:
        return self._request("GET", "/api/v1/catalog/pricing/me", response_field="personal-pricing")

    def edit_image_files(
        self, fields: Mapping[str, str], images: list[tuple[str, bytes, str]], *, idempotency_key: str,
    ) -> dict:
        if not images or any(not name or not content or not mime for name, content, mime in images):
            raise ValueError("provide nonempty image files")
        if "stream" in fields or any(not isinstance(value, str) for value in fields.values()):
            raise ValueError("fields must be non-streaming form strings")
        options = _submit_args(fields, idempotency_key)
        return self._request(
            "POST", "/v1/images/edits", submit_key=idempotency_key, response_field="data",
            data=dict(fields), files=[("image[]", image) for image in images], headers=options["headers"],
        )

    def create_media_upload(self, metadata: Mapping[str, object]) -> dict:
        return self._request("POST", "/v1/media/uploads", json=dict(metadata), response_field="upload_url")

    def create_video(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return self._request(
            "POST", "/v1/videos/generations", submit_key=idempotency_key, **_submit_args(payload, idempotency_key),
        )

    def get_video(self, request_id: str) -> dict:
        return self._request("GET", _video_path(request_id), expected_video_id=request_id)

    def wait_video(self, request_id: str, *, deadline: float = 600, interval: float = 1) -> dict:
        """Poll only the accepted ID. Return done/failed/expired with no new submission."""
        _poll_limits(deadline, interval)
        path = _video_path(request_id)
        finish = monotonic() + deadline
        attempt = 0
        while (remaining := finish - monotonic()) > 0:
            retry_after = None
            try:
                status = self._request(
                    "GET", path, expected_video_id=request_id, timeout=min(remaining, self._http.timeout.read),
                )
            except APIError as exc:
                if exc.status != 429:
                    raise
                retry_after = exc.retry_after_seconds
            else:
                if status["status"] in {"done", "failed", "expired"}:
                    return status
            delay = _poll_delay(interval, attempt, retry_after)
            if delay >= finish - monotonic():
                break
            sleep(delay)
            attempt += 1
        raise TransportError("Video wait deadline reached; resume with the original request ID")

    def download_video(self, request_id: str) -> bytes:
        return self._request("GET", _video_path(request_id, "/content"), raw=True)


class AsyncClient:
    """Async equivalent of Client, with the same deliberate no-retry policy."""

    def __init__(
        self, base_url: str, api_key: str, *, timeout: float = 30,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(transport=transport, **_options(base_url, api_key, timeout))

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(
        self, method: str, path: str, *, raw: bool = False,
        submit_key: str | None = None, expected_video_id: str | None = None,
        response_field: str | None = None, **kwargs,
    ):
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.RequestError:
            if submit_key is not None:
                raise SubmissionUnknown(submit_key) from None
            raise TransportError("API request did not complete") from None
        return _result(
            response, raw=raw, submit_key=submit_key, expected_video_id=expected_video_id,
            response_field=response_field,
        )

    async def list_models(self) -> dict:
        return await self._request("GET", "/v1/models")

    async def _generate_json(self, path: str, field: str, payload: Mapping[str, object], key: str) -> dict:
        if payload.get("stream", False) is not False:
            raise ValueError("this method accepts non-streaming JSON only")
        return await self._request(
            "POST", path, submit_key=key, response_field=field, **_submit_args(payload, key),
        )

    async def chat_completions(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return await self._generate_json("/v1/chat/completions", "choices", payload, idempotency_key)

    async def create_response(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return await self._generate_json("/v1/responses", "output", payload, idempotency_key)

    async def create_image(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return await self._generate_json("/v1/images/generations", "data", payload, idempotency_key)

    async def edit_image(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return await self._generate_json("/v1/images/edits", "data", payload, idempotency_key)

    async def _stream_json(self, path: str, payload: Mapping[str, object], key: str) -> AsyncIterator[dict]:
        options = _submit_args({**payload, "stream": True}, key)
        events = _Events(path)
        try:
            async with self._http.stream("POST", path, **options) as response:
                if not response.is_success:
                    await response.aread()
                    raise _error(response)
                if response.headers.get("content-type", "").split(";", 1)[0].strip() != "text/event-stream":
                    raise SubmissionUnknown(key)
                async for chunk in response.aiter_bytes():
                    for event in events.feed(chunk):
                        yield event
                    if events.done:
                        return
        except (httpx.RequestError, ValueError):
            raise SubmissionUnknown(key) from None
        raise SubmissionUnknown(key)

    def stream_chat_completions(
        self, payload: Mapping[str, object], *, idempotency_key: str,
    ) -> AsyncIterator[dict]:
        return self._stream_json("/v1/chat/completions", payload, idempotency_key)

    def stream_response(self, payload: Mapping[str, object], *, idempotency_key: str) -> AsyncIterator[dict]:
        return self._stream_json("/v1/responses", payload, idempotency_key)

    async def get_balance(self) -> dict:
        return await self._request("GET", "/v1/balance", response_field="balance_rub")

    async def list_my_pricing(self) -> list[dict]:
        return await self._request("GET", "/api/v1/catalog/pricing/me", response_field="personal-pricing")

    async def edit_image_files(
        self, fields: Mapping[str, str], images: list[tuple[str, bytes, str]], *, idempotency_key: str,
    ) -> dict:
        if not images or any(not name or not content or not mime for name, content, mime in images):
            raise ValueError("provide nonempty image files")
        if "stream" in fields or any(not isinstance(value, str) for value in fields.values()):
            raise ValueError("fields must be non-streaming form strings")
        options = _submit_args(fields, idempotency_key)
        return await self._request(
            "POST", "/v1/images/edits", submit_key=idempotency_key, response_field="data",
            data=dict(fields), files=[("image[]", image) for image in images], headers=options["headers"],
        )

    async def create_media_upload(self, metadata: Mapping[str, object]) -> dict:
        return await self._request("POST", "/v1/media/uploads", json=dict(metadata), response_field="upload_url")

    async def create_video(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return await self._request(
            "POST", "/v1/videos/generations", submit_key=idempotency_key, **_submit_args(payload, idempotency_key),
        )

    async def get_video(self, request_id: str) -> dict:
        return await self._request("GET", _video_path(request_id), expected_video_id=request_id)

    async def wait_video(self, request_id: str, *, deadline: float = 600, interval: float = 1) -> dict:
        """Poll only the accepted ID. Return done/failed/expired with no new submission."""
        _poll_limits(deadline, interval)
        path = _video_path(request_id)
        finish = monotonic() + deadline
        attempt = 0
        while (remaining := finish - monotonic()) > 0:
            retry_after = None
            try:
                status = await self._request(
                    "GET", path, expected_video_id=request_id, timeout=min(remaining, self._http.timeout.read),
                )
            except APIError as exc:
                if exc.status != 429:
                    raise
                retry_after = exc.retry_after_seconds
            else:
                if status["status"] in {"done", "failed", "expired"}:
                    return status
            delay = _poll_delay(interval, attempt, retry_after)
            if delay >= finish - monotonic():
                break
            await asyncio.sleep(delay)
            attempt += 1
        raise TransportError("Video wait deadline reached; resume with the original request ID")

    async def download_video(self, request_id: str) -> bytes:
        return await self._request("GET", _video_path(request_id, "/content"), raw=True)
