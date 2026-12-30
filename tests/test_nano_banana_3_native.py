import base64
import io
from contextlib import asynccontextmanager
from decimal import Decimal

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from test_native_inference import setup

from app.generations.models import Generation
from app.inference.images import ImageResultDimensionsMismatch, _valid_profile_image_bounds, image_usage


@pytest.mark.parametrize(
    "resolution,protocol",
    [("1k", "generations"), ("2k", "generations"), ("4k", "generations"), ("8k", "generations"), ("8k", "edits")],
)
@pytest.mark.parametrize("requested,returned", [(1, 1), (4, 2)])
@pytest.mark.parametrize("representation", ["url", "b64_json"])
@pytest.mark.parametrize("encoding", ["JPEG", "PNG"])
async def test_new_model_settlement_and_replay(
    client, db_session, monkeypatch, resolution, protocol, requested, returned, representation, encoding,
):
    calls = []
    buf = io.BytesIO()
    dimensions = (1024, 1024)
    if resolution == "8k":
        dimensions = (10880, 6120)
    Image.new("L", dimensions, 96).save(buf, format=encoding)
    content = buf.getvalue()
    result_url = f"https://example.org/generated.{encoding.lower()}"
    result = {"b64_json": base64.b64encode(content).decode()} if representation == "b64_json" else {"url": result_url}

    def download(request):
        assert str(request.url) == result_url
        return httpx.Response(200, content=content, headers={"Content-Type": Image.MIME[encoding]})

    @asynccontextmanager
    async def public_client(**kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(download), **kwargs) as session:
            yield session

    monkeypatch.setattr("app.infrastructure.public_http.public_http_client", public_client)

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": [result] * returned})

    prices = {"1K": Decimal("2.42"), "2K": Decimal("2.42"), "4K": Decimal("3.02"), "8K": Decimal("4.00")}
    costs = {"1K": Decimal(".02"), "2K": Decimal(".02"), "4K": Decimal(".025"), "8K": Decimal(".03")}
    rates = [("default", tier, "generation", prices[tier], costs[tier]) for tier in prices]
    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model="nano-banana-3", category="image", rates=rates
    )
    headers = {**headers, "Idempotency-Key": "nb3-settlement"}
    body = {
        "model": "nano-banana-3",
        "prompt": "Cup",
        "resolution": resolution,
        "n": requested,
        "response_format": representation,
    }
    if protocol == "edits":
        body["images"] = [{"image_url": "https://example.org/ref.jpg"}]
    endpoint = f"/v1/images/{protocol}"
    try:
        response = await client.post(endpoint, headers=headers, json=body)
        assert response.status_code == 200, response.text
        assert response.json()["data"] == [result] * returned
        replay = await client.post(endpoint, headers=headers, json=body)
        assert replay.status_code == 200, replay.text
        assert replay.json() == response.json()
        generation = (await db_session.execute(select(Generation))).scalar_one()
        assert generation.status == "completed"
        assert generation.actual_charge_rub == prices[resolution.upper()] * returned
        assert generation.actual_provider_cost_usdt == costs[resolution.upper()] * returned
        assert generation.usage_snapshot == {resolution.upper(): returned}
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("1000000") - prices[resolution.upper()] * returned
        assert len(calls) == 1
    finally:
        await upstream.aclose()


async def test_register_8k_is_idempotent_and_does_not_change_4k(db_session, monkeypatch):
    from app.catalog.models import Model, PartnerPrice, PartnerPriceHistory
    from app.catalog.nano_banana_3 import eight_k_price, register_production_8k
    from app.providers.models import ProviderModelCapability

    async def quoted_fx(db):
        return {"rate": Decimal("84.50"), "source": "manual_fallback", "automatic_at": None}

    monkeypatch.setattr("app.billing.fx.current_fx", quoted_fx)

    model = Model(slug="nano-banana-3", name="Nano Banana 3", modality="image", status="production")
    db_session.add(model)
    await db_session.flush()
    existing = PartnerPrice(
        model_id=model.id, mode="default", resolution="4K", billing_unit="generation",
        price_rub=Decimal("3.02"), new_partner_price_rub=Decimal("3.02"), provider_cost_usdt=Decimal(".025"),
    )
    db_session.add(existing)
    await db_session.flush()
    payload = eight_k_price(Decimal("84.50"), Decimal(".30"))
    await register_production_8k(db_session, payload)
    await register_production_8k(db_session, payload)
    rows = (await db_session.scalars(select(PartnerPrice).order_by(PartnerPrice.resolution))).all()
    assert [(row.resolution, row.price_rub, row.provider_cost_usdt) for row in rows] == [
        ("4K", Decimal("3.02"), Decimal(".025")), ("8K", Decimal("4.00"), Decimal(".03")),
    ]
    history = (await db_session.scalars(select(PartnerPriceHistory))).one()
    assert (history.resolution, history.new_price_rub, history.old_price_rub) == ("8K", Decimal("4.00"), None)
    cap = (await db_session.scalars(select(ProviderModelCapability))).one()
    assert (cap.provider, cap.resolution, cap.billing_unit, cap.is_active) == ("argolink", "8K", "generation", True)
    cap.is_active = False
    await db_session.flush()
    with pytest.raises(ValueError, match="existing_8k_capability_requires_review"):
        await register_production_8k(db_session, payload)


def test_8k_raster_budget_and_minimum_resolution():
    body = {"model": "nano-banana-3", "resolution": "8k", "n": 1}
    assert _valid_profile_image_bounds(body, 10880, 6120)
    assert _valid_profile_image_bounds(body, 10880, 7000)
    assert _valid_profile_image_bounds(body, 20000, 1040)
    assert not _valid_profile_image_bounds(body, 50000, 50000)
    buf = io.BytesIO()
    Image.new("L", (4096, 2304), 96).save(buf, format="JPEG")
    response = {"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}]}
    with pytest.raises(ImageResultDimensionsMismatch):
        image_usage(body, response)


@pytest.mark.parametrize("representation", ["url", "b64_json"])
async def test_valid_large_result_is_delivered_and_replayed_without_photo_byte_cap(
    client, db_session, monkeypatch, representation,
):
    from app.infrastructure.config import get_settings

    # Reproduce the old file-size and generic JSON ceilings without a huge test fixture.
    monkeypatch.setattr(get_settings(), "media_image_max_bytes", 1024)
    monkeypatch.setattr(get_settings(), "native_response_max_bytes", 1024)
    buf = io.BytesIO()
    # URL case tests a real >32 MiB raster (uncompressed BMP) plus base64 replay.
    Image.new("L", (10880, 6120), 96).save(buf, format="BMP" if representation == "url" else "PNG")
    content = buf.getvalue()
    assert len(content) > (32 * 1024 * 1024 if representation == "url" else 1024)
    url = "https://example.org/large-original.bmp"
    result = {"url": url} if representation == "url" else {"b64_json": base64.b64encode(content).decode()}
    downloads = []
    calls = []

    def download(request):
        downloads.append(str(request.url))
        return httpx.Response(200, content=content)

    @asynccontextmanager
    async def public_client(**kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(download), **kwargs) as session:
            yield session

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": [result]})

    monkeypatch.setattr("app.infrastructure.public_http.public_http_client", public_client)
    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model="nano-banana-3", category="image",
        rates=[("default", tier, "generation", Decimal("4.00"), Decimal(cost))
               for tier, cost in [("1K", ".02"), ("2K", ".02"), ("4K", ".025"), ("8K", ".03")]],
    )
    headers = {**headers, "Idempotency-Key": "large-photo-original"}
    body = {
        "model": "nano-banana-3", "prompt": "Cup", "resolution": "8k", "n": 1,
        "response_format": representation, "images": [{"image_url": "https://example.org/ref.jpg"}],
    }
    try:
        for _ in range(2):
            response = await client.post("/v1/images/edits", headers=headers, json=body)
            assert response.status_code == 200, response.text[:300]
            assert response.json()["data"] == [result]
        generation = (await db_session.execute(select(Generation))).scalar_one()
        assert generation.status == "completed"
        assert generation.actual_charge_rub == Decimal("4.00")
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("999996")
        assert len(calls) == 1
        assert downloads == ([url] if representation == "url" else [])
    finally:
        await upstream.aclose()
