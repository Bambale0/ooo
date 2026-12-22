import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

import pytest

from app.catalog.comparison import RateSnapshot, Variant, compare_rates
from app.catalog.estimates import FxSnapshot, UsageLine, estimate
from app.catalog.openrouter_rates import OpenRouterMapping, parse_catalog

NOW = datetime(2026, 12, 22, tzinfo=UTC)
EXPIRY = NOW + timedelta(hours=2)
SOURCE = "https://example.org/api/v1/models"
VARIANT = dict(model="sample", version="v1", modality="text", mode="default", tier="standard",
               resolution="none", size="none", reference="none", unit="input_token")
MODEL = {"id": "demo/model", "canonical_slug": "demo/model-v1",
         "architecture": {"output_modalities": ["text"], "input_modalities": ["text"]},
         "pricing": {"prompt": "0.0000005", "completion": "0.0000012", "input_cache_read": "0"}}


def read(*models, **params):
    mapping = OpenRouterMapping(
        model_id="demo/model", canonical_slug="demo/model-v1", variant=Variant(**(VARIANT | params)),
    )
    return parse_catalog(json.dumps({"data": list(models)}).encode(), mapping, source_url=SOURCE,
                         retrieved_at=NOW, expires_at=EXPIRY)


def test_token_rates_and_snapshot_evidence():
    row = read(MODEL)
    assert row.digest == sha256(json.dumps({"data": [MODEL]}).encode()).hexdigest()
    assert row.price == Decimal("0.0000005") and row.per == 1
    assert row.source_url == SOURCE and row.fee_profile == "inference_only"
    assert row.snapshot_id == read(MODEL).snapshot_id
    assert read(MODEL, unit="output_token").snapshot_id != row.snapshot_id
    assert read(MODEL, unit="output_token").price == Decimal("0.0000012")
    assert read(MODEL, unit="cache_read_token").price == 0
    assert read(MODEL, unit="cache_write_token").price is None
    local = RateSnapshot(**(row.model_dump() | dict(source="catalog", currency="RUB", price=Decimal(40),
                                                     per=1000000, snapshot_id="own")))
    basket = (UsageLine(catalog=local, other=row, volume=1000000),)
    fx = FxSnapshot(snapshot_id="fx", rub_per_usd=Decimal(100), retrieved_at=NOW, expires_at=EXPIRY)
    result = estimate(basket, as_of=NOW, fx=fx, max_lines=1, max_volume=1000000)
    assert result.monthly.other_rub == Decimal("50.00")
    assert result.monthly.saving_rub == Decimal("10.00")
    assert compare_rates(local, row, EXPIRY) == "stale"


@pytest.mark.parametrize("changes", [
    {"canonical_slug": "demo/model-v2"}, {"id": "demo/model:free"},
    {"pricing": {"prompt": "-1", "completion": "-1"}}, {"pricing": {"prompt": "0"}},
    {"pricing": {"prompt": "0", "completion": 0.1}}, {"pricing": {"prompt": "NaN", "completion": "1"}},
    {"pricing": MODEL["pricing"] | {"overrides": [{"min_prompt_tokens": 4000}]}},
    {"pricing": MODEL["pricing"] | {"request": "0.02"}},
    {"pricing": MODEL["pricing"] | {"new_mandatory_fee": "0.01"}},
    {"architecture": {"output_modalities": ["image"], "input_modalities": ["text"]}},
])
def test_unconfirmed_rates_never_become_an_exact_quote(changes):
    with pytest.raises(ValueError):
        read(MODEL | changes)


@pytest.mark.parametrize("unsupported", [
    {"tier": "flex"}, {"tier": "cheapest"}, {"unit": "image"}, {"unit": "audio_token"},
    {"modality": "video"}, {"reference": "image"}, {"mode": "batch"},
])
def test_no_media_or_route_inference(unsupported):
    with pytest.raises(ValueError):
        read(MODEL, **unsupported)


def test_missing_or_duplicate_identity():
    with pytest.raises(ValueError):
        read()
    with pytest.raises(ValueError):
        read(MODEL, MODEL)
