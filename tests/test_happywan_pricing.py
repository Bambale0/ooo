from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.catalog.happywan_pricing import happywan_rate, happywan_usage
from app.contracts.registry import validate_request, video_reserve_seconds
from app.inference.accounting import charges
from app.inference.service import quote
from app.providers.video_contract import validate_video_request

BODY = {"model": "happywan", "resolution": "720p", "prompt": "A winter forest", "duration": 5}
REFS = {"reference_videos": [{"url": "https://example.test/clip.mp4"}]}


def test_fractional_video_usage_uses_standard_rate():
    seconds = happywan_usage(
        {"output_seconds": 5, "reference_video_seconds": 3, "billed_seconds": 8, "billed_seconds_exact": "7.4"},
        reserved=50, has_video_input=True,
    )
    rate = happywan_rate(Decimal("0.058"), Decimal("83.25"))
    charge, cost = charges(
        {"seconds": {"retail": str(rate), "cost": "0.058"}},
        {"seconds": seconds},
        round_charge_up=True,
    )
    assert seconds == "7.4"
    assert charge == Decimal("44.67")
    assert cost == Decimal("0.4292")


@pytest.mark.parametrize(
    "exact", [None, "NaN", "19.999", "99", 0, True],
)
def test_video_ref_missing_or_invalid_exact_usage_requires_reconciliation(exact):
    with pytest.raises(ValueError, match="invalid_happywan_usage"):
        happywan_usage(
            {"output_seconds": 5, "reference_video_seconds": 3, "billed_seconds": 8, "billed_seconds_exact": exact},
            reserved=50, has_video_input=True,
        )


def test_native_quote_reserves_input_and_output_but_not_image_or_audio():
    rate = SimpleNamespace(
        mode="default", resolution="720p", billing_unit="second",
        price_rub=Decimal("6.04"), provider_cost_usdt=Decimal("0.058"),
    )
    body = {**BODY, **REFS}
    assert validate_request("videos/generations", body) == body
    assert quote("videos/generations", body, [rate], fx=Decimal("83.25"))[1] == {"seconds": 50}
    assert video_reserve_seconds(
        {**BODY, "reference_audios": [{"url": "https://example.test/music.mp3"}]}
    ) == 5
    edit = {key: value for key, value in body.items() if key != "duration"}
    edit["omni_reference_task_type"] = "edit"
    assert validate_request("videos/generations", edit) == edit
    assert video_reserve_seconds(edit) == 90
    with pytest.raises(ValueError, match="invalid_edit_request"):
        validate_request("videos/generations", {**edit, "duration": 5})
    with pytest.raises(ValueError, match="unsupported_generation_control"):
        validate_request("videos/generations", {**body, "seed": 1})
    with pytest.raises(ValueError, match="native_video_endpoint_required"):
        validate_video_request(SimpleNamespace(model_slug="happywan"))


@pytest.mark.parametrize("configured_partner", [False, True])
async def test_native_happywan_settles_exact_usage_once(
    client, db_session, monkeypatch, configured_partner,
):
    import httpx
    from sqlalchemy import select
    from test_native_inference import setup

    from app.billing.models import LedgerEntry
    from app.generations.models import Generation
    from app.generations.service import dispatch_generation_to_provider, poll_generation_provider
    from app.infrastructure.config import get_settings
    from app.providers.argolink import ArgoLinkAdapter

    def upstream(request):
        if request.method == "POST":
            return httpx.Response(202, json={"request_id": "happywan-exact-fixture"})
        return httpx.Response(200, json={
            "request_id": "happywan-exact-fixture", "model": "happywan", "status": "done",
            "usage": {"output_seconds": 5, "reference_video_seconds": 3, "billed_seconds": 8,
                      "billed_seconds_exact": 7.4},
        })

    partner, headers, provider = await setup(
        db_session, monkeypatch, upstream, model="happywan", category="video",
        rates=[("default", "720p", "second", Decimal("6.13"), Decimal("0.058"))],
    )
    monkeypatch.setattr(
        get_settings(), "happywan_only_tm_partner_id", partner.id if configured_partner else "different-id",
    )
    monkeypatch.setattr(get_settings(), "rub_per_usdt", Decimal("84.50"))
    expected = Decimal("45.34")
    monkeypatch.setattr(
        "app.generations.service.get_partner_provider_adapter",
        AsyncMock(return_value=ArgoLinkAdapter(api_key="mock-test-key", client=provider)),
    )
    try:
        public = await client.get("/api/v1/catalog/pricing")
        personal = await client.get("/api/v1/catalog/pricing/me", headers=headers)
        assert public.status_code == personal.status_code == 200
        for response in (public, personal):
            rate = next(item for item in response.json() if item["model_slug"] == "happywan")
            assert Decimal(rate["price_rub"]) == Decimal("6.12625")
        submitted = await client.post("/v1/videos/generations", headers=headers, json={**BODY, **REFS})
        assert submitted.status_code == 202, submitted.text
        generation = await db_session.get(Generation, submitted.json()["request_id"])
        assert generation.request_payload["reserved_units"]["seconds"] == 50
        assert generation.actual_charge_rub is None
        attempt = await dispatch_generation_to_provider(db_session, generation)
        attempt.next_poll_at = None
        await db_session.commit()
        await poll_generation_provider(db_session, generation)
        await db_session.commit()
        assert generation.status == "completed"
        assert generation.usage_snapshot == {"seconds": "7.4"}
        assert generation.actual_charge_rub == expected
        await poll_generation_provider(db_session, generation)
        ledger = (await db_session.scalars(select(LedgerEntry).where(LedgerEntry.generation_id == generation.id))).all()
        assert [(entry.operation_type, entry.amount_rub) for entry in ledger] == [
            ("generation_usage_charge", -expected),
        ]
    finally:
        await provider.aclose()


async def test_draft_smoke_visibility_and_scope(client, db_session, monkeypatch):
    from sqlalchemy import select
    from test_native_inference import setup

    from app.catalog.models import Model
    from app.infrastructure.config import get_settings

    partner, headers, provider = await setup(
        db_session, monkeypatch, lambda _: None, model="happywan", category="video",
        rates=[("default", "720p", "second", Decimal("6.13"), Decimal("0.058"))],
    )
    model = await db_session.scalar(select(Model).where(Model.slug == "happywan"))
    model.status = "draft"
    await db_session.commit()
    partner_telegram_id = partner.telegram_id
    monkeypatch.setattr(get_settings(), "happywan_smoke_admin_partner_id", partner.id)
    try:
        rejected = await client.post("/v1/videos/generations", headers=headers, json=BODY)
        assert rejected.status_code == 404
        # A dashboard role alone does not grant supplier canary access.
        await db_session.refresh(partner)
        partner.is_admin = True
        await db_session.commit()
        rejected_role = await client.post(
            "/v1/videos/generations", headers={**headers, "Idempotency-Key": "rejected-role"}, json=BODY,
        )
        assert rejected_role.status_code == 404
        monkeypatch.setattr(get_settings(), "admin_telegram_id", partner_telegram_id)
        await db_session.refresh(partner)
        partner.is_admin = False
        await db_session.commit()
        assert "happywan" not in (await client.get("/api/v1/catalog/models")).text
        admitted = await client.post(
            "/v1/videos/generations", headers={**headers, "Idempotency-Key": "admitted-canary"}, json=BODY,
        )
        assert admitted.status_code == 202, admitted.text
        assert "happywan" not in (await client.get("/api/v1/catalog/models")).text
    finally:
        await provider.aclose()


async def test_draft_upload_tickets_are_limited_to_verified_operator(client, db_session, monkeypatch):
    import httpx
    from sqlalchemy import select
    from test_native_inference import setup

    from app.catalog.models import Model
    from app.infrastructure.config import get_settings

    calls = []

    def upload_ticket(request):
        calls.append(request.url.path)
        return httpx.Response(201, json={
            "upload_url": "https://example.test/temporary-put",
            "media_url": "https://example.test/temporary-read",
        })

    partner, headers, provider = await setup(
        db_session, monkeypatch, upload_ticket, model="happywan", category="video",
        rates=[("default", "720p", "second", Decimal("6.13"), Decimal("0.058"))],
    )
    model = await db_session.scalar(select(Model).where(Model.slug == "happywan"))
    model.status = "draft"
    settings = get_settings()
    monkeypatch.setattr(settings, "happywan_smoke_admin_partner_id", partner.id)
    telegram_id = partner.telegram_id
    await db_session.commit()
    body = {"model": "happywan", "type": "image", "content_type": "image/jpeg", "size_bytes": 100}
    try:
        assert (await client.post("/v1/media/uploads", json=body)).status_code == 401
        result = await client.post("/v1/media/uploads", json=body, headers=headers)
        assert result.status_code == 404
        assert calls == []
        monkeypatch.setattr(settings, "admin_telegram_id", telegram_id)
        result = await client.post("/v1/media/uploads", json=body, headers=headers)
        assert result.status_code == 201
        assert result.json()["media_url"] == "https://example.test/temporary-read"
        assert calls == ["/v1/media/uploads"]
    finally:
        await provider.aclose()
