import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.catalog.comparison import Variant
from app.catalog.kie_rates import KieMapping, read_price

NOW = datetime(2026, 12, 22, tzinfo=UTC)
TTL = timedelta(hours=4)
URL = "https://example.org/pricing"


def card(resolution="1K", mode="default"):
    return {"modelDescription": f"Demo, {resolution} {mode}", "interfaceType": "image",
            "creditPrice": "8", "usdPrice": "0.04", "creditUnit": "per image", "discountPrice": False}


def mapping(resolution="1K", mode="default"):
    variant = Variant(model="sample", version="v1", modality="image", mode=mode, resolution=resolution, tier="standard",
                      size="default", reference="none" if mode == "default" else "image", unit="image")
    return KieMapping(description=card(resolution, mode)["modelDescription"], variant=variant)


def page(*rows, when=NOW, index=None):
    seed = {"fetchedAt": when.isoformat(), "rows": list(rows)}
    props = {"pricingSeed": seed, "pricingIndex": {"rows": index or []}}
    return ('<script id="__NEXT_DATA__" type="application/json">' +
            json.dumps({"props": {"pageProps": props}}) + '</script>').encode()


def read(raw, config=None, **changes):
    defaults = dict(status=200, retrieved_at=NOW, source_url=URL, ttl=TTL, usd_per_credit=Decimal("0.005"))
    return read_price(raw, config or mapping(), **(defaults | changes))


@pytest.mark.parametrize("resolution", ["1K", "2K", "4K"])
@pytest.mark.parametrize("mode", ["default", "edit"])
def test_mapping_requires_explicit_mode_and_resolution(resolution, mode):
    row = card(resolution, mode)
    result = read(page(row), mapping(resolution, mode))
    assert result.variant.mode == mode and result.variant.resolution == resolution
    assert result.price == Decimal("0.04") and result.per == 1
    assert result.expires_at == NOW + TTL


@pytest.mark.parametrize("raw", [
    b"blocked", b"<script>{}</script>", page(card(), card()), page(card("2K")),
    page(card(mode="edit")), page(index=[{"fromUsd": "0.01", "variants": 4}]),
    page(card() | {"creditUnit": "per second"}), page(card() | {"discountPrice": True}),
    page(card() | {"creditPrice": "unknown"}), page(card() | {"usdPrice": "0.03"}),
    page(card() | {"creditPrice": 8.0}), page(card(), when=NOW - TTL), page(card(), when=NOW + TTL),
])
def test_bad_or_stale_pages_cannot_generate_an_active_snapshot(raw):
    with pytest.raises(ValueError):
        read(raw)


@pytest.mark.parametrize("status", [403, 429, 500])
def test_http_failure_rejected_even_with_cached_body(status):
    with pytest.raises(ValueError):
        read(page(card()), status=status)


def test_bonus_is_explicit_and_never_uses_an_ambiguous_conversion():
    with pytest.raises(ValueError):
        read(page(card()), usd_per_credit=None)
    with pytest.raises(ValueError):
        read(page(card()), usd_per_credit=0.005)
    standard = read(page(card()))
    bonus = read(page(card()), bonus=Decimal("0.25"), profile="bulk")
    assert standard.price == Decimal("0.04") and bonus.price == Decimal("0.032")
    assert bonus.snapshot_id != standard.snapshot_id
    with pytest.raises(ValueError):
        read(page(card()), bonus=Decimal("0.25"))


def test_reference_seconds_cannot_be_charged_at_output_only_price():
    row = card() | {"modelDescription": "Demo, 720p with video", "creditUnit": "per second", "interfaceType": "video"}
    fields = mapping().variant.model_dump() | dict(modality="video", resolution="720p", reference="video")
    for unit in ("second", "reference_second"):
        config = KieMapping(description=row["modelDescription"], variant=Variant(**(fields | {"unit": unit})))
        with pytest.raises(ValueError):
            read(page(row), config)
        assert read(page(row), KieMapping(description=config.description, variant=config.variant,
                                          reference_billed=True)).variant.unit == unit
