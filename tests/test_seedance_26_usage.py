import pytest

from app.catalog.seedance_26_pricing import seedance_26_usage

BASE = {"output_seconds": 5, "reference_video_seconds": 3, "billed_seconds": 8}


@pytest.mark.parametrize(("usage", "has_input", "expected"), [
    ({**BASE, "billed_seconds_exact": "9.00"}, True, "9"),
    ({"output_seconds": 5, "reference_video_seconds": 7, "billed_seconds": 12,
      "billed_seconds_exact": "11.50"}, True, "11.5"),
    ({"output_seconds": 5, "reference_video_seconds": 0, "billed_seconds": 5}, False, "5"),
])
def test_use_receipt_not_legacy_whole_seconds(usage, has_input, expected):
    assert seedance_26_usage(usage, reserved=35, output_seconds=5, has_video_input=has_input) == expected


@pytest.mark.parametrize("changes", [
    {"billed_seconds_exact": "8.99"}, {"billed_seconds_exact": "35.01"},
    {"billed_seconds_exact": None}, {"billed_seconds_exact": "9.001"},
    {"output_seconds": 6}, {"reference_video_seconds": True}, {"billed_seconds": 7},
])
def test_bad_receipt_requires_reconciliation(changes):
    with pytest.raises(ValueError, match="invalid_seedance_26_usage"):
        seedance_26_usage({**BASE, "billed_seconds_exact": "9", **changes},
                          reserved=35, output_seconds=5, has_video_input=True)


async def test_exact_receipt_settles_once_after_reconciliation(client, db_session, monkeypatch):
    from decimal import Decimal
    from unittest.mock import AsyncMock

    import httpx
    from sqlalchemy import select
    from test_native_inference import setup

    from app.billing.models import LedgerEntry
    from app.catalog.models import Model
    from app.generations.models import Generation
    from app.generations.service import dispatch_generation_to_provider, poll_generation_provider
    from app.providers.argolink import ArgoLinkAdapter

    slug = "seedance-2.6"
    submissions, receipts = [], [{**BASE}, {**BASE, "billed_seconds_exact": 9.5}]

    def handler(request):
        if request.method == "POST":
            submissions.append(request.content)
            return httpx.Response(202, json={"request_id": "seedance-26-receipt-fixture"})
        return httpx.Response(200, json={
            "request_id": "seedance-26-receipt-fixture", "status": "done",
            "usage": receipts.pop(0),
        })

    _, headers, upstream = await setup(
        db_session, monkeypatch, handler, model=slug, category="video",
        rates=[
            ("default", "720p", "second", Decimal("20"), Decimal("0.10")),
            ("video_input", "720p", "second", Decimal("10"), Decimal("0.05")),
        ],
    )
    monkeypatch.setattr("app.generations.service.get_partner_provider_adapter",
                        AsyncMock(return_value=ArgoLinkAdapter(api_key="mock-test-key", client=upstream)))
    body = {"model": slug, "prompt": "Follow @Video 1", "resolution": "720p", "duration": 5,
            "reference_videos": [{"url": "https://example.com/ref.mp4"}]}
    try:
        # Even a catalog row marked production cannot bypass the actual release hold.
        blocked = await client.post("/v1/videos/generations", headers=headers, json=body)
        assert blocked.status_code == 404
        assert not submissions
        upload = await client.post("/v1/media/uploads", headers=headers, json={"model": slug, "type": "video"})
        assert upload.status_code == 404
        for path in ("/v1/models", "/api/v1/catalog/models", "/api/v1/catalog/pricing",
                     "/api/v1/catalog/pricing/me"):
            catalogue = await client.get(path, headers=headers)
            assert catalogue.status_code == 200
            assert slug not in catalogue.text
        # Exercise only this fixture's money path once its smoke is verified.
        model = await db_session.scalar(select(Model).where(Model.slug == slug))
        model.has_successful_smoke = model.has_public_docs = model.has_provider_integration = True
        await db_session.commit()
        response = await client.post("/v1/videos/generations", headers=headers, json=body)
        assert response.status_code == 202, response.text
        generation = await db_session.get(Generation, response.json()["request_id"])
        assert generation.request_payload["reserved_units"]["seconds"] == 35
        duplicate = await client.post("/v1/videos/generations", headers=headers, json=body)
        assert duplicate.json()["request_id"] == generation.id
        attempt = await dispatch_generation_to_provider(db_session, generation)
        attempt.next_attempt_at = attempt.next_poll_at = None
        await db_session.commit()
        await poll_generation_provider(db_session, generation)
        await db_session.commit()
        assert generation.status == "reconciliation_required"
        assert generation.actual_charge_rub is None
        attempt.next_attempt_at = attempt.next_poll_at = None
        await db_session.commit()
        await poll_generation_provider(db_session, generation)
        await db_session.commit()
        assert generation.status == "completed"
        assert generation.usage_snapshot == {"seconds": "9.5"}
        assert generation.actual_charge_rub == Decimal("95.00")
        await poll_generation_provider(db_session, generation)
        entries = list(await db_session.scalars(select(LedgerEntry).where(LedgerEntry.generation_id == generation.id)))
        assert [(entry.operation_type, entry.amount_rub) for entry in entries] == [
            ("generation_usage_charge", Decimal("-95.00")),
        ]
        assert len(submissions) == 1
    finally:
        await upstream.aclose()
