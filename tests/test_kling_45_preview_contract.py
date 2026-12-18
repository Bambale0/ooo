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
