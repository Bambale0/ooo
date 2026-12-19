from decimal import Decimal

import pytest

from app.api.model_integration import model_document
from app.catalog.seedance_26_pricing import seedance_26_price_plan
from app.contracts.registry import validate_request, video_reserve_seconds

MODEL = "seedance-2.6-flash"
BASE = {"model": MODEL, "prompt": "A calm scene", "resolution": "1080p", "duration": 30}
IMAGE = {"url": "https://example.com/image.jpg"}
VIDEO = {"url": "https://example.com/video.mp4"}
AUDIO = {"url": "https://example.com/audio.wav"}


def test_flash_supports_documented_reference_counts_and_reserves_video_bound():
    request = {**BASE, "reference_images": [IMAGE] * 10, "reference_videos": [VIDEO] * 5,
               "reference_audios": [AUDIO] * 5, "generate_audio": False}
    assert validate_request("videos/generations", request) == request
    assert video_reserve_seconds(request) == 60


def test_flash_accepts_first_and_last_frames_in_adaptive_mode():
    request = {**BASE, "start_image": IMAGE, "end_image": IMAGE, "aspect_ratio": "adaptive"}
    assert validate_request("videos/generations", request) == request


@pytest.mark.parametrize(("changes", "code"), [
    ({"resolution": "480p"}, "unsupported_resolution"),
    ({"resolution": "4k"}, "unsupported_resolution"),
    ({"duration": 3}, "invalid_duration"),
    ({"n": 2}, "invalid_n"),
    ({"reference_images": [IMAGE] * 11}, "reference_limit_exceeded"),
    ({"reference_videos": [VIDEO] * 6}, "reference_limit_exceeded"),
    ({"reference_audios": [AUDIO]}, "audio_requires_visual_reference"),
    ({"start_image": IMAGE, "aspect_ratio": "9:16"}, "unsupported_aspect_ratio"),
    ({"start_image": IMAGE, "prompt": " "}, "prompt_required"),
    ({"prompt": "a" * 15001}, "prompt_too_long"),
    ({"draft": True}, "invalid_draft_request"),
    ({"omni_reference_task_type": "edit"}, "invalid_edit_request"),
    ({"omni_reference_task_type": "extend"}, "invalid_extend_request"),
])
def test_flash_rejects_unsupported_controls(changes, code):
    with pytest.raises(ValueError, match=f"^{code}$"):
        validate_request("videos/generations", {**BASE, **changes})


def test_flash_has_four_margin_35_rates():
    rows = seedance_26_price_plan(Decimal("84.50"), model_slug=MODEL)
    assert {(r["mode"], r["resolution"]): r["amount_rub"] for r in rows} == {
        ("default", "720p"): "11.22", ("default", "1080p"): "22.49",
        ("video_input", "720p"): "6.69", ("video_input", "1080p"): "13.39",
    }


def test_flash_docs_show_its_own_resolutions_and_supported_modes():
    doc = model_document(MODEL, "Seedance 2.6 Flash", "https://example.com")
    assert any("720p, 1080p" in line for line in doc.details)
    assert all("4k" not in line.lower() for line in doc.details)
    assert any(body.get("end_image") for _, body in doc.examples)
    assert any(body.get("reference_videos") for _, body in doc.examples)


def live_flash():
    return {
        "id": MODEL, "category": "video", "endpoint": "/v1/videos/generations",
        "pricing": {"effective": {
            "currency": "USD", "billing_mode": "video", "unit": "second",
            "generation_per_unit": Decimal("0.0863"), "reference_video_multiplier": Decimal("0.5957"),
            "tiers": [
                {"label": "720p", "price": Decimal("0.0863")},
                {"label": "1080p", "price": Decimal("0.173"), "reference_video_multiplier": Decimal("0.5952")},
            ],
        }},
    }


async def test_flash_disabled_stage_is_idempotent_and_stays_out_of_public_catalog(db_session, monkeypatch):
    from sqlalchemy import select

    from app.catalog.access import catalog_access_clause
    from app.catalog.models import Model
    from app.catalog.seedance_26_registration import register_disabled_seedance_26
    from app.infrastructure.config import get_settings

    fx = Decimal("84.50")
    monkeypatch.setattr(get_settings(), "rub_per_usdt", fx)
    for count in (4, 0):
        report = await register_disabled_seedance_26(db_session, fx=fx, live=live_flash(), model_slug=MODEL)
        assert report == {"status": "disabled", "new_prices": count, "new_capabilities": count}
    model = await db_session.scalar(select(Model).where(Model.slug == MODEL))
    assert not model.has_successful_smoke
    # Even corrupt data cannot accidentally expose a blocked contract.
    model.status = "production"
    model.has_successful_smoke = True
    await db_session.flush()
    assert await db_session.scalar(select(Model).where(Model.slug == MODEL, catalog_access_clause())) is None


def test_flash_rejects_base_model_evidence_before_a_live_lookup():
    from app.catalog.seedance_26_activation import checked_release_evidence

    with pytest.raises(ValueError, match="activation_not_reviewed"):
        checked_release_evidence(b'{"model":"seedance-2.6"}', model_slug=MODEL)
