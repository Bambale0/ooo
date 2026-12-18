from decimal import Decimal

import pytest

from app.contracts.registry import MODELS, validate_request, video_default_resolution, video_reserve_seconds

MODEL = "kling-4.5-preview"
FRAME = {"url": "https://example.org/still.png"}
BODY = {"model": MODEL, "prompt": "The camera tracks right"}


@pytest.mark.parametrize("changes,seconds", [
    ({}, 5),
    ({"duration": 45, "start_image": FRAME, "end_image": FRAME, "generate_audio": False}, 45),
    ({"duration": 4, "draft": True, "size": "854x480"}, 4),
    ({"draft_task": {"id": "public-draft-generation-id"}, "prompt": None}, None),
])
def test_reviewed_modes_preserve_payload(changes, seconds):
    body = {**BODY, **changes}
    if seconds is None:
        del body["prompt"]
    assert validate_request("videos/generations", body) == body
    assert video_reserve_seconds(body) == (45 if seconds is None else seconds)


@pytest.mark.parametrize("changes", [
    {"duration": 3}, {"duration": 46}, {"duration": True}, {"duration": 5, "seconds": 5},
    {"resolution": "480p"}, {"draft": True, "resolution": "1080p"},
    {"size": "1280x720"}, {"size": "1920x1081"}, {"end_image": FRAME},
    {"reference_images": []}, {"reference_videos": [FRAME]}, {"reference_audios": [FRAME]},
    {"start_image": {"url": "http://example.org/still.png"}},
    {"seed": 1}, {"watermark": True}, {"generate_audio": 0},
    {"prompt": "а" * 20001}, {"draft_task": {"id": "draft-id"}, "duration": 10},
])
def test_rejects_unreviewed_or_conflicting_input_before_reserve(changes):
    with pytest.raises(ValueError):
        validate_request("videos/generations", {**BODY, **changes})


def test_reference_rates_and_resolution():
    assert video_default_resolution(MODEL) == "1080p"
    assert MODELS[MODEL]["procurement"]["tiers"] == [
        {"label": "480p", "price": Decimal("0.0392")},
        {"label": "1080p", "price": Decimal("0.1576")},
    ]


def test_public_reference_is_neutral_and_hidden_until_enabled():
    from app.api.native_video_reference import render_native_video_reference

    assert MODEL not in render_native_video_reference("ru", set())
    for lang in ("ru", "en"):
        rendered = render_native_video_reference(lang, {MODEL})
        assert MODEL in rendered and "draft_task" not in rendered and "request_id" in rendered
        opt_in = render_native_video_reference(lang, {MODEL}, kling_draft_conversion=True)
        assert "draft_task" in opt_in
        assert "argolink" not in rendered.lower()
        assert "private-draft-task" not in rendered


async def test_register_approved_gross_margin_is_decimal_and_keeps_model_closed(db_session, monkeypatch):
    from app.catalog.kling_45_preview import price_plan, register_kling_45_preview

    async def fixed_fx(_):
        return {"rate": Decimal("83.2852")}

    # Unit quote at reviewed FX; catalog writes use the real project FX fixture.
    with monkeypatch.context() as scoped:
        scoped.setattr("app.catalog.kling_45_preview.current_fx", fixed_fx)
        rates = await price_plan(db_session)
        assert [r.price_rub for r in rates] == [Decimal("5.02"), Decimal("20.19")]
    model = await register_kling_45_preview(db_session)
    assert model.status == "draft"
    assert model.has_successful_smoke is False


async def test_kling_draft_conversion_default_rejects_before_reserve(client, db_session, monkeypatch):
    from sqlalchemy import func, select
    from test_native_inference import setup

    from app.billing.models import CoverageLedgerEntry
    from app.generations.models import Generation
    from app.infrastructure.config import get_settings

    assert get_settings().kling_45_draft_conversion_enabled is False
    _, headers, upstream = await setup(
        db_session, monkeypatch, lambda _: pytest.fail("No paid provider HTTP in rejection"),
        model=MODEL, category="video",
        rates=[("default", "1080p", "second", Decimal("80"), Decimal(".1576"))],
    )
    try:
        result = await client.post("/v1/videos/generations", headers=headers, json={
            "model": MODEL, "draft_task": {"id": "public-draft-generation-id"},
        })
        assert result.status_code == 422 and "unsupported_generation_control" in result.text
        assert await db_session.scalar(select(func.count()).select_from(CoverageLedgerEntry)) == 0
        assert await db_session.scalar(select(func.count()).select_from(Generation).where(
            Generation.status != "failed",
        )) == 0
    finally:
        await upstream.aclose()
