"""Small synchronous and asynchronous client for the public Neironych API."""

import math
import re
from collections.abc import Mapping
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
) -> dict | bytes:
    if not response.is_success:
        raise _error(response)
    if raw:
        return response.content
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        if submit_key is not None and response_field is not None:
            if isinstance(body.get(response_field), list):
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

    def create_video(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return self._request(
            "POST", "/v1/videos/generations", submit_key=idempotency_key, **_submit_args(payload, idempotency_key),
        )

    def get_video(self, request_id: str) -> dict:
        return self._request("GET", _video_path(request_id), expected_video_id=request_id)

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

    async def create_video(self, payload: Mapping[str, object], *, idempotency_key: str) -> dict:
        return await self._request(
            "POST", "/v1/videos/generations", submit_key=idempotency_key, **_submit_args(payload, idempotency_key),
        )

    async def get_video(self, request_id: str) -> dict:
        return await self._request("GET", _video_path(request_id), expected_video_id=request_id)

    async def download_video(self, request_id: str) -> bytes:
        return await self._request("GET", _video_path(request_id, "/content"), raw=True)
