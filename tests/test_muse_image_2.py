"""Reviewed Muse Image 2 contract, fixed price and returned-image settlement."""
import base64
import io
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PIL import Image

from app.api.model_integration import model_document
from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request
from app.inference.accounting import charges
from app.inference.images import image_usage
from app.inference.service import quote

MODEL = "muse-image-2"
BODY = {"model": MODEL, "prompt": "A geometric study"}
REFS = [{"image_url": "https://example.com/ref.png"}] * 10


def test_catalog_and_examples():
    entry = MODELS[MODEL]
    assert list(variants(entry)) == [
        ("default", "1K", "generation", Decimal("0.004")),
        ("default", "2K", "generation", Decimal("0.004")),
    ]
    doc = model_document(MODEL, "Muse Image 2", "https://example.com")
    assert {p for p, _ in doc.examples} == {"images/generations", "images/edits"}
    assert any("size" in b for _, b in doc.examples)
    assert "argolink" not in str(doc).lower()


@pytest.mark.parametrize("body,protocol", [
    ({**BODY, "resolution": "1k", "n": 4, "output_format": "jpeg"}, "images/generations"),
    ({**BODY, "size": "2688x1520", "n": 4}, "images/generations"),
    ({**BODY, "resolution": "2k", "images": REFS, "output_format": "png"}, "images/edits"),
])
def test_reviewed_request(body, protocol):
    assert validate_request(protocol, body) == body


@pytest.mark.parametrize("changes,protocol", [
    ({"n": 5}, "images/generations"),
    ({"size": "511x512"}, "images/generations"),
    ({"size": "3072x2048"}, "images/generations"),
    ({"size": "256x2048"}, "images/generations"),
    ({"size": "1024x1024", "resolution": "2k"}, "images/generations"),
    ({"size": "1024x1024", "aspect_ratio": "1:1"}, "images/generations"),
    ({"output_format": "gif"}, "images/generations"),
    ({"images": REFS + REFS[:1]}, "images/edits"),
])
def test_bad_request(changes, protocol):
    with pytest.raises(ValueError):
        validate_request(protocol, {**BODY, **changes})


@pytest.mark.parametrize("controls,tier", [
    ({"resolution": "1k"}, "1K"), ({"resolution": "2k"}, "2K"),
    ({"size": "2688x1520"}, "2K"), ({"size": "1024x1024"}, "1K"),
])
def test_reserve_and_settle_each_returned_image(controls, tier):
    prices = [
        SimpleNamespace(mode="default", resolution=t, billing_unit="generation",
                        price_rub=Decimal("1.50"), provider_cost_usdt=Decimal("0.004"))
        for t in ("1K", "2K")
    ]
    body = validate_request("images/edits", {**BODY, **controls, "images": REFS, "n": 4})
    rates, reserved, actual_tier = quote("images/edits", body, prices, fx=Decimal("90"))
    assert actual_tier == tier and reserved == {tier: 4}
    assert charges(rates, reserved) == (Decimal("6.00"), Decimal("0.016"))
    raw = io.BytesIO()
    # Supplier-selected dimensions and format are accepted unchanged; the
    # documented procurement tariff is identical for every returned image.
    Image.new("RGB", (800, 600), "blue").save(raw, format="WEBP")
    image = {"b64_json": base64.b64encode(raw.getvalue()).decode()}
    actual = image_usage(body, {"data": [image, image]})
    assert actual == {tier: 2}
    assert charges(rates, actual) == (Decimal("3.00"), Decimal("0.008"))


def test_fixed_retail_for_all_partner_cohorts():
    from app.catalog.muse_image_2 import price_plan
    from app.dashboard.playground_controls import playground_controls

    plan = price_plan(Decimal("90"), Decimal("0.35"))
    assert [p.price_rub for p in plan] == [Decimal("1.50"), Decimal("1.50")]
    assert [p.provider_cost_usdt for p in plan] == [Decimal("0.004"), Decimal("0.004")]
    controls = playground_controls(MODEL)
    assert controls["references"]["images"] == 10
    assert controls["n"]["max"] == 4
    assert controls["resolutions"] == ["1k", "2k"]
    assert controls["output_formats"] == ["png", "jpeg"]
    assert controls["custom_size"]["max_pixels"] == 4608000


async def test_draft_registration_and_exact_rates(db_session):
    from sqlalchemy import select

    from app.catalog.models import PartnerPrice
    from app.catalog.muse_image_2 import price_plan, register_draft
    from app.providers.models import ProviderModelCapability

    plan = price_plan(Decimal("90"), Decimal("0.35"))
    model = await register_draft(db_session, plan)
    assert model.status == "draft" and model.has_successful_smoke is False
    again = await register_draft(db_session, plan)
    assert again.id == model.id
    prices = list(await db_session.scalars(select(PartnerPrice).where(PartnerPrice.model_id == model.id)))
    caps = list(await db_session.scalars(select(ProviderModelCapability).where(
        ProviderModelCapability.model_id == model.id)))
    assert {(p.resolution, p.price_rub, p.new_partner_price_rub) for p in prices} == {
        ("1K", Decimal("1.50"), Decimal("1.50")), ("2K", Decimal("1.50"), Decimal("1.50")),
    }
    assert len(caps) == 2 and all(c.is_active for c in caps)


@pytest.mark.parametrize("protocol,controls", [
    ("images/generations", {"resolution": "1k", "n": 2, "output_format": "jpeg"}),
    ("images/edits", {"size": "2688x1520", "n": 2, "images": REFS, "output_format": "png"}),
])
async def test_native_wire_replay_and_settlement(client, db_session, monkeypatch, protocol, controls):
    import json

    import httpx
    from sqlalchemy import select
    from test_native_inference import setup

    from app.generations.models import Generation

    sent = []
    raw = io.BytesIO()
    Image.new("RGB", (800, 600), "blue").save(raw, format="PNG")
    encoded = base64.b64encode(raw.getvalue()).decode()

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    rates = [
        ("default", tier, "generation", Decimal("1.50"), Decimal("0.004"))
        for tier in ("1K", "2K")
    ]
    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model=MODEL, category="image", rates=rates,
    )
    body = {**BODY, **controls, "response_format": "b64_json"}
    try:
        response = await client.post("/v1/" + protocol, headers=headers, json=body)
        assert response.status_code == 200, response.text
        assert response.json()["data"][0]["b64_json"] == encoded
        repeat = await client.post("/v1/" + protocol, headers=headers, json=body)
        assert repeat.status_code == 200 and repeat.content == response.content
        assert sent == [body]
        generation = await db_session.scalar(select(Generation))
        assert generation.actual_charge_rub == Decimal("1.50")
        assert generation.actual_provider_cost_usdt == Decimal("0.004")
        assert partner.balance_rub == Decimal("1000000") - Decimal("1.50")
    finally:
        await upstream.aclose()


def test_unreviewed_evidence_never_allows_release():
    from app.catalog.muse_image_2 import check_smoke_evidence

    with pytest.raises(ValueError, match="reviewed_muse_smoke_evidence_mismatch"):
        check_smoke_evidence(b'{"model":"muse-image-2","status":"done"}')


async def test_activation_requires_reviewed_exact_evidence(db_session, monkeypatch):
    import hashlib

    from app.catalog import muse_image_2

    # Synthetic digest only to exercise gate mechanics, not a production receipt.
    raw = b"reviewed model evidence fixture"
    monkeypatch.setattr(muse_image_2, "REVIEWED_SMOKE_SHA256", hashlib.sha256(raw).hexdigest())
    plan = muse_image_2.price_plan(Decimal("90"), Decimal("0.35"))
    model = await muse_image_2.register_draft(db_session, plan)
    with pytest.raises(ValueError, match="reviewed_muse_smoke_evidence_mismatch"):
        await muse_image_2.activate_draft(db_session, plan, b"wrong evidence")
    assert model.status == "draft" and model.has_successful_smoke is False
    enabled = await muse_image_2.activate_draft(db_session, plan, raw)
    assert enabled.status == "production" and enabled.has_successful_smoke is True
