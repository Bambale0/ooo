"""Short-lived playground inputs, separate from customer generation assets."""

import asyncio
import hashlib
import hmac
import logging
import re
from datetime import timedelta
from ipaddress import ip_address
from posixpath import normpath
from urllib.parse import unquote, urlsplit

from fastapi import HTTPException
from sqlalchemy import delete, select

from app.contracts.registry import normalized_video
from app.infrastructure.config import get_settings
from app.infrastructure.database import SessionLocal
from app.infrastructure.public_http import _public_address
from app.infrastructure.retry import utc_now
from app.media.models import PlaygroundUpload

LOGGER = logging.getLogger(__name__)
PATH = "/media/playground/"
UPLOAD_TTL = timedelta(hours=1)
RUN_TTL = timedelta(hours=24)
MAX_UPLOAD = 10 * 1024 * 1024
MAX_UPLOADS = 20


def token_for(asset_id, partner_id):
    secret = get_settings().provider_credentials_master_key
    if not secret:
        raise HTTPException(503, "playground_upload_unavailable")
    return hmac.new(secret.encode(), f"playground-input:{asset_id}:{partner_id}".encode(), hashlib.sha256).hexdigest()


def asset_url(asset):
    return mint_url(asset.id, asset.partner_id)


def mint_url(asset_id, partner_id):
    base = get_settings().public_api_base_url.rstrip("/")
    prefix = get_settings().api_prefix.rstrip("/")
    return f"{base}{prefix}{PATH}{asset_id}/{token_for(asset_id, partner_id)}"


def _public_literal(host):
    try:
        return _public_address(str(ip_address(host)))
    except ValueError:
        # Hostnames are passed to the provider. Any gateway download already
        # goes through DNS-validated, pinned PublicHTTPTransport.
        return True


def _urls(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"url", "image_url"} and isinstance(child, str):
                yield child
            else:
                yield from _urls(child)
    elif isinstance(value, list):
        for child in value:
            yield from _urls(child)


async def check_inputs(db, partner_id, body, *, video=False, retain=False):
    own_host = urlsplit(get_settings().public_api_base_url).hostname
    path = get_settings().api_prefix.rstrip("/") + PATH
    expected = set()
    if video:
        body = normalized_video(body)
    for value in _urls(body):
        try:
            url = urlsplit(value)
            if value.startswith("data:"):
                continue
            host = url.hostname
            if (url.scheme != "https" or not host or url.username or url.password or url.fragment
                    or len(value) > 8192 or any(ord(char) < 33 for char in value) or url.port == 0):
                raise ValueError
            normalized_path = normpath(unquote(url.path))
            if host.rstrip(".") == own_host and normalized_path.startswith(path):
                asset_id, token = normalized_path.removeprefix(path).split("/")
                if not re.fullmatch(r"[a-f0-9]{64}", token) or len(asset_id) != 36:
                    raise ValueError
                if not hmac.compare_digest(token, token_for(asset_id, partner_id)):
                    raise ValueError
                if value != mint_url(asset_id, partner_id):
                    raise ValueError
                expected.add(asset_id)
            elif host in {"localhost", "localhost.localdomain"} or not _public_literal(host):
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, "invalid_playground_reference") from exc
    if not expected:
        return
    now = utc_now()
    query = select(PlaygroundUpload).where(
        PlaygroundUpload.partner_id == partner_id,
        PlaygroundUpload.id.in_(sorted(expected)),
        PlaygroundUpload.expires_at > now,
    ).order_by(PlaygroundUpload.id)
    if retain:
        query = query.with_for_update()
    assets = (await db.scalars(query)).all()
    if len(assets) != len(expected):
        raise HTTPException(422, "invalid_playground_reference")
    if retain:
        for asset in assets:
            asset.expires_at = now + RUN_TTL
        # The provider must be able to read the extended expiry during inference.
        await db.commit()


async def cleanup_once(db):
    expired = select(PlaygroundUpload.id).where(PlaygroundUpload.expires_at <= utc_now()).order_by(
        PlaygroundUpload.expires_at, PlaygroundUpload.id,
    ).limit(100).with_for_update(skip_locked=True)
    result = await db.execute(delete(PlaygroundUpload).where(PlaygroundUpload.id.in_(expired)))
    await db.commit()
    return result.rowcount


async def cleanup_loop():
    while True:
        try:
            async with SessionLocal() as db:
                while await cleanup_once(db) == 100:
                    pass
        except Exception:
            LOGGER.exception("playground_upload_cleanup_failed")
        await asyncio.sleep(3600)


def detected_type(content):
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content[4:8] == b"ftyp" and len(content) >= 16:
        return "video/mp4"
    if content.startswith(b"ID3") or content[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}:
        return "audio/mpeg"
    if content[:4] == b"RIFF" and content[8:12] == b"WAVE":
        return "audio/wav"
    return None
