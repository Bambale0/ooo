"""Opaque, short-lived navigation context, never a login credential."""
import hashlib
import json
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

import redis.asyncio as redis
from redis.exceptions import RedisError

from app.infrastructure.config import get_settings

Audience = Literal["web", "telegram"]
TOKEN = re.compile(r"[A-Za-z0-9_-]{32}")
TTL = 300


@asynccontextmanager
async def _redis() -> AsyncIterator[redis.Redis]:
    client = redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=3)
    try:
        yield client
    finally:
        await client.aclose()


def _key(token: str) -> str:
    return "onboarding:navigation:v1:" + hashlib.sha256(token.encode("ascii")).hexdigest()


def locale(value: str) -> str:
    return "en" if value == "en" else "ru"


async def issue(partner_id: str, audience: Audience, language: str) -> str | None:
    token = secrets.token_urlsafe(24)
    payload = json.dumps([partner_id, audience, locale(language)], separators=(",", ":"))
    try:
        async with _redis() as store:
            if await store.set(_key(token), payload, ex=TTL, nx=True):
                return token
    except RedisError:
        pass
    return None


async def consume(token: str, partner_id: str, audience: Audience) -> str | None:
    if TOKEN.fullmatch(token) is None:
        return None
    try:
        async with _redis() as store:
            key = _key(token)
            raw = await store.get(key)
            if raw is None:
                return None
            value = json.loads(raw)
            if (
                not isinstance(value, list) or len(value) != 3
                or value[:2] != [partner_id, audience] or value[2] not in ("en", "ru")
            ):
                return None
            # A foreign authenticated account cannot burn the valid link.
            # Immutable SET NX + GETDEL allows exactly one rightful consumer.
            return value[2] if await store.getdel(key) == raw else None
    except (RedisError, ValueError, RecursionError):
        return None
