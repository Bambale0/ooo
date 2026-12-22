"""Offline adapter for reviewed OpenRouter text mappings, without purchase fees or optional tools."""

import json
import re
from datetime import datetime
from decimal import Decimal
from hashlib import sha256

from app.catalog.comparison import FrozenInput, Label, RateSnapshot, Variant

_VERSION = "openrouter-text-v1"
_FIELDS = {"input_token": "prompt", "output_token": "completion",
           "cache_read_token": "input_cache_read", "cache_write_token": "input_cache_write"}
# The base quote is explicitly text only, without tools, extended cache or media.
_OPTIONAL = {"image", "image_output", "image_token", "audio", "audio_output", "input_audio_cache",
             "web_search", "input_cache_write_1h"}


class OpenRouterMapping(FrozenInput):
    """Trusted configuration only. No matching by similar display names or model families."""

    model_id: Label
    canonical_slug: Label
    variant: Variant


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate catalog field")
        result[key] = value
    return result


def _decimal(value: object) -> Decimal:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}(?:[.][0-9]{1,24})?", value):
        raise ValueError("missing, variable or malformed rate")
    return Decimal(value)


def parse_catalog(raw: bytes, mapping: OpenRouterMapping, *, source_url: str,
                  retrieved_at: datetime, expires_at: datetime) -> RateSnapshot:
    """Parse a bounded response from the trusted fetcher. A rejection must not replace good data."""
    variant = mapping.variant
    if (variant.modality != "text" or variant.unit not in _FIELDS or variant.mode != "default"
            or variant.tier != "standard" or variant.reference != "none"
            or variant.size != "none" or variant.resolution != "none" or ":" in mapping.model_id):
        raise ValueError("unsupported route or unit")
    payload = json.loads(raw, object_pairs_hook=_unique)
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("invalid catalog")
    matches = [row for row in rows if row.get("id") == mapping.model_id]
    if len(matches) != 1 or matches[0].get("canonical_slug") != mapping.canonical_slug:
        raise ValueError("missing or ambiguous model revision")
    model = matches[0]
    info = model.get("architecture")
    if not isinstance(info, dict):
        raise ValueError("missing model architecture")
    for field in ("input_modalities", "output_modalities"):
        if not isinstance(info.get(field), list) or "text" not in info[field]:
            raise ValueError("not a text endpoint")
    pricing = model.get("pricing")
    if not isinstance(pricing, dict) or pricing.get("overrides", []) != []:
        raise ValueError("missing or conditional pricing")
    if pricing.keys() - set(_FIELDS.values()) - _OPTIONAL - {"overrides", "request", "internal_reasoning"}:
        raise ValueError("unreviewed billing component")
    for field in ("request", "internal_reasoning"):
        if _decimal(pricing.get(field, "0")):
            raise ValueError("additional usage required")
    rates = {field: _decimal(pricing[field]) for field in _FIELDS.values() if field in pricing}
    if not {"prompt", "completion"} <= rates.keys():
        raise ValueError("incomplete text pricing")
    digest = sha256(raw).hexdigest()
    identity = json.dumps([_VERSION, source_url, digest, retrieved_at.isoformat(), expires_at.isoformat(),
                           mapping.model_dump(mode="json")], sort_keys=True, separators=(",", ":"))
    return RateSnapshot(
        source="openrouter", snapshot_id=sha256(identity.encode()).hexdigest(), variant=variant,
        currency="USD", price=rates.get(_FIELDS[variant.unit]), per=1, fee_profile="inference_only",
        fee_fraction=Decimal(0), discount_fraction=Decimal(0), source_url=source_url,
        retrieved_at=retrieved_at, valid_from=retrieved_at, expires_at=expires_at,
        parser_version=_VERSION, digest=digest, confidence="verified", mapping="exact",
    )
