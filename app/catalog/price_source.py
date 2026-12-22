"""One bounded public price read per source and cooldown. No database or publication side effects."""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.infrastructure.config import Settings


class SourceError(Exception):
    """Fixed diagnostic codes only. Do not propagate provider responses."""


@dataclass(frozen=True)
class Document:
    url: str
    retrieved_at: datetime
    raw: bytes = field(repr=False)


async def _body(response: httpx.Response, media: str, cap: int) -> bytes:
    if response.status_code != 200:
        if response.is_redirect:
            raise SourceError("redirect")
        raise SourceError({403: "forbidden", 429: "rate_limit"}.get(response.status_code, "status"))
    headers = response.headers
    if (headers.get("content-type", "").split(";")[0].strip().lower() != media
            or headers.get("content-encoding", "identity").lower() != "identity" or "content-range" in headers):
        raise SourceError("payload")
    size = headers.get("content-length")
    if size is not None and (len(size) > 10 or not size.isascii() or not size.isdecimal() or int(size) > cap):
        raise SourceError("payload")
    result = bytearray()
    async for chunk in response.aiter_raw():
        if len(result) + len(chunk) > cap:
            raise SourceError("payload")
        result.extend(chunk)
    if not result or (size is not None and len(result) != int(size)):
        raise SourceError("payload")
    return bytes(result)


async def fetch_source(name: str, redis: Redis, settings: Settings, *,
                       transport: httpx.AsyncBaseTransport | None = None) -> Document:
    """No client credentials, arbitrary URLs, shared cookies, redirects or in-request retries."""
    if name == "kie":
        enabled, url, media = settings.price_kie_enabled, settings.price_kie_url, "text/html"
    elif name == "openrouter":
        enabled, url, media = settings.price_openrouter_enabled, settings.price_openrouter_url, "application/json"
    else:
        raise SourceError("unknown")
    if not enabled:
        raise SourceError("disabled")
    timeout = settings.price_source_timeout_seconds
    try:
        # Keep the slot even on cancellation or rejection. No retry loop on upstream errors.
        async with asyncio.timeout(timeout):
            try:
                allowed = await redis.set(f"comparison:v1:fetch:{name}", "1", nx=True,
                                          ex=settings.price_source_cooldown_seconds)
            except RedisError:
                raise SourceError("gate_unavailable") from None
            if not allowed:
                raise SourceError("cooldown")
            async with httpx.AsyncClient(
                timeout=timeout, trust_env=False, follow_redirects=False, transport=transport,
                headers={"Accept": media, "Accept-Encoding": "identity"},
            ) as client:
                async with client.stream("GET", url) as response:
                    raw = await _body(response, media, settings.price_source_max_bytes)
                    return Document(url, datetime.now(UTC), raw)
    except (TimeoutError, httpx.HTTPError):
        raise SourceError("transport") from None
