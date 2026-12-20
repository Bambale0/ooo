"""Optional first-touch campaign context. Never contains email, URL, or user content."""

import hashlib
import json
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta

import redis.asyncio as redis
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from app.acquisition.models import PartnerAcquisition
from app.infrastructure.config import get_settings

COOKIE = "__Host-neironych_acq"
TTL = 30 * 24 * 3600
HANDOFF_TTL = 15 * 60
POLICY = "opt-in-first-touch-v1"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_SLUG = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_log = logging.getLogger(__name__)


def normalize(source: str, medium: str = "", campaign: str = "") -> dict[str, str] | None:
    values = [value.strip().lower() for value in (source, medium, campaign)]
    if not values[0] or any(value and not _SLUG.fullmatch(value) for value in values):
        return None
    return dict(zip(("source", "medium", "campaign"), values, strict=True))


def _store():
    return redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=1, socket_connect_timeout=1)


def _key(kind: str, value: str) -> str:
    return f"acq:{kind}:" + hashlib.sha256(value.encode()).hexdigest()


def _decode(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        body = json.loads(raw)
        fields = normalize(body["source"], body["medium"], body["campaign"])
        when = datetime.fromisoformat(body["captured_at"])
        if fields is None or when.tzinfo is None:
            return None
        if not timedelta(0) <= datetime.now(UTC) - when <= timedelta(seconds=TTL):
            return None
        return {**fields, "captured_at": when.isoformat()}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


async def capture(candidate: dict, existing: str, *, telegram: bool = False) -> str | None:
    if not get_settings().acquisition_enabled:
        return None
    try:
        async with _store() as store:
            saved = _decode(await store.get(_key("web", existing))) if _TOKEN.fullmatch(existing) else None
            if saved is not None and not telegram:
                return None  # Do not refresh the first-touch cookie or its TTL.
            token = secrets.token_urlsafe(32)
            option = saved or {**candidate, "captured_at": datetime.now(UTC).isoformat()}
            kind, ttl = ("handoff", HANDOFF_TTL) if telegram else ("web", TTL)
            return token if await store.set(_key(kind, token), json.dumps(option), nx=True, ex=ttl) else None
    except RedisError:
        _log.warning("acquisition_store_unavailable")
        return None


async def accept_telegram_handoff(one_time_token: str, telegram_id: str) -> None:
    if not get_settings().acquisition_enabled or not _TOKEN.fullmatch(one_time_token):
        return
    try:
        async with _store() as store:
            candidate = _decode(await store.getdel(_key("handoff", one_time_token)))
            if candidate is not None:
                await store.set(_key("telegram", telegram_id), json.dumps(candidate), nx=True, ex=TTL)
    except RedisError:
        _log.warning("acquisition_store_unavailable")


async def load_context(token: str = "", *, telegram_id: str | None = None) -> dict | None:
    if not get_settings().acquisition_enabled or (telegram_id is None and not _TOKEN.fullmatch(token)):
        return None
    try:
        async with _store() as store:
            key = _key("telegram", telegram_id) if telegram_id is not None else _key("web", token)
            return _decode(await store.get(key))
    except RedisError:
        _log.warning("acquisition_store_unavailable")
        return None


async def bind_new_partner(db, partner, context: dict | None, *, channel: str) -> None:
    if context is None or not get_settings().acquisition_enabled or partner.is_admin:
        return
    try:
        async with db.begin_nested():
            if await db.get(PartnerAcquisition, partner.id) is None:
                db.add(PartnerAcquisition(
                    partner_id=partner.id, source=context["source"], medium=context["medium"] or None,
                    campaign=context["campaign"] or None, captured_at=datetime.fromisoformat(context["captured_at"]),
                    policy=POLICY, channel=channel,
                ))
                await db.flush()
    except SQLAlchemyError:
        # Optional measurement must never invalidate a committed registration or credit.
        _log.warning("acquisition_bind_unavailable")
