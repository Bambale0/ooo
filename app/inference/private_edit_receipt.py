"""Opt-in NB2 multipart result receipt contract; never raw refs or provider URLs."""

import re
import uuid
from decimal import Decimal

from fastapi import HTTPException

from app.infrastructure.config import get_settings

HEADER = "x-private-edit-receipt"
VERSION = "v1"
MARKER = "private_edit_receipt_v1"
MODEL = "nano-banana-2"
PROTOCOL = "images/edits"
STORED_CONTENT = "stored-private-edit-v1"


def canonical_uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def opt_in(values, *, protocol, body, files, idempotency_key, client_request_id):
    if not values:
        return None
    if values != [VERSION]:
        raise HTTPException(422, "invalid_private_edit_receipt_contract")
    if (
        protocol != PROTOCOL
        or set(body) != {"model", "prompt", "n", "resolution", "aspect_ratio", "response_format"}
        or body.get("model") != MODEL
        or type(body.get("n")) is not int
        or body["n"] != 1
        or str(body.get("resolution", "")).lower() != "1k"
        or body.get("aspect_ratio") != "1:1"
        or body.get("response_format") != "b64_json"
        or not files
        or not 1 <= len(files) <= 3
        or any(name != "image[]" for name, _ in files)
        or not canonical_uuid(idempotency_key)
        or client_request_id != idempotency_key
    ):
        raise HTTPException(422, "invalid_private_edit_receipt_contract")
    settings = get_settings()
    if not settings.private_edit_receipt_enabled or settings.media_storage_backend != "local":
        raise HTTPException(503, "private_edit_receipt_unavailable")
    return VERSION


def has_marker(generation):
    snapshot = generation.request_payload or {}
    return isinstance(snapshot, dict) and MARKER in snapshot


def receipt_identity(generation, *, request_id, api_key_id):
    snapshot = generation.request_payload or {}
    if not isinstance(snapshot, dict):
        return False
    marker = snapshot.get(MARKER)
    request_hash = snapshot.get("request_hash")
    return (
        isinstance(marker, dict)
        and marker.get("version") == VERSION
        and generation.model_slug == MODEL
        and generation.mode == PROTOCOL
        and snapshot.get("protocol") == PROTOCOL
        and generation.idempotency_key == request_id
        and snapshot.get("client_request_id") == request_id
        and snapshot.get("api_key_id") == api_key_id
        and isinstance(request_hash, str)
        and re.fullmatch(r"[0-9a-f]{64}", request_hash) is not None
    )


def charged_completed(generation):
    return (
        generation.status == "completed"
        and generation.billing_status == "charged"
        and isinstance(generation.actual_charge_rub, Decimal)
        and generation.actual_charge_rub.is_finite()
        and generation.actual_charge_rub > 0
    )


def result_record(generation, asset):
    """Immutable stored object metadata, validated before exposing a content path."""
    if not charged_completed(generation) or asset is None:
        return None
    snapshot = generation.request_payload or {}
    if not isinstance(snapshot, dict):
        return None
    marker = snapshot.get(MARKER)
    if not isinstance(marker, dict) or marker.get("version") != VERSION:
        return None
    result = marker.get("result")
    if not isinstance(result, dict) or set(result) != {"asset_id", "sha256", "size_bytes", "mime"}:
        return None
    digest = result["sha256"]
    if (
        not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        or type(result["size_bytes"]) is not int
        or result["size_bytes"] <= 0
        or result["asset_id"] != asset.id
        or result["size_bytes"] != asset.byte_size
        or not isinstance(result["mime"], str)
        or not (result["mime"].startswith("image/") or result["mime"] == "application/octet-stream")
        or result["mime"] != asset.content_type
        or asset.generation_id != generation.id
        or asset.partner_id != generation.partner_id
        or asset.kind != "image"
        or asset.status != "stored"
        or asset.provider_content_url != STORED_CONTENT
        or not asset.storage_key
        or not asset.storage_key.startswith(f"images/{MODEL}/{generation.id}/{digest}.")
        or asset.storage_backend != "local"
    ):
        return None
    return result
