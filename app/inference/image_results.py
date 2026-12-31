"""Persist verified original single image bytes for reviewed durable contracts."""

from __future__ import annotations

import base64
import binascii
import hashlib
import mimetypes

from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.generations.models import Generation
from app.inference.images import _valid_profile_image_bounds, open_generated_raster
from app.inference.private_edit_receipt import MARKER, MODEL, STORED_CONTENT, VERSION
from app.infrastructure.config import get_settings
from app.media.models import MediaAsset
from app.media.service import build_partner_media_url
from app.media.storage import get_media_storage


async def persist_single_image(
    db: AsyncSession,
    generation: Generation,
    data: dict,
    *,
    private_edit: bool = False,
) -> MediaAsset:
    if private_edit and (
        generation.model_slug != MODEL
        or generation.mode != "images/edits"
        or (generation.request_payload or {}).get(MARKER) != {"version": VERSION}
    ):
        raise ValueError("invalid_private_edit_marker")
    items = data.get("data")
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise ValueError("image_result_count_unrecoverable")
    encoded = items[0].get("b64_json")
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("image_result_missing_bytes")
    settings = get_settings()
    try:
        content = base64.b64decode(encoded, validate=True)
    except binascii.Error as exc:
        raise ValueError("image_result_invalid_base64") from exc
    if not content:
        raise ValueError("image_result_missing_bytes")
    try:
        with open_generated_raster(content) as img:
            mime = Image.MIME.get(img.format or "", "")
            if not _valid_profile_image_bounds({"model": generation.model_slug}, img.width, img.height):
                raise ValueError("image_result_invalid_dimensions")
            img.verify()
        with open_generated_raster(content) as img:
            img.load()
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("image_result_corrupt") from exc
    # MIME only labels the original bytes; an unmapped decoder is not a failure.
    mime = mime if mime.startswith("image/") else "application/octet-stream"
    ext = mimetypes.guess_extension(mime, strict=False) or ".img"
    digest = hashlib.sha256(content).hexdigest()
    namespace = MODEL if private_edit else "nano-banana-2.1"
    key = f"images/{namespace}/{generation.id}/{digest}{ext}"
    storage = get_media_storage()
    await storage.put(key=key, content=content, content_type=mime)
    asset = MediaAsset(
        generation_id=generation.id,
        partner_id=generation.partner_id,
        kind="image",
        status="stored",
        provider="argolink",
        provider_content_url=STORED_CONTENT if private_edit else "stored-image",
        storage_backend=settings.media_storage_backend,
        storage_key=key,
        public_url="pending",
        content_type=mime,
        byte_size=len(content),
    )
    db.add(asset)
    await db.flush()
    asset.public_url = build_partner_media_url(asset.id)
    generation.result_url = asset.public_url
    generation.request_payload = {
        **(generation.request_payload or {}),
        "result_urls": [asset.public_url],
        **(
            {
                MARKER: {
                    "version": VERSION,
                    "result": {"asset_id": asset.id, "sha256": digest, "size_bytes": len(content), "mime": mime},
                }
            }
            if private_edit
            else {}
        ),
    }
    await db.flush()
    return asset
