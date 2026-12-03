from decimal import Decimal

import pytest

from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request
from app.inference.images import image_usage


def test_seedream_flash_explicit_profile_and_cost():
    entry = MODELS["seedream-5.0-flash"]
    assert entry["image"]["max_references"] == 8
    assert list(variants(entry)) == [
        ("default", "1K", "generation", Decimal(".009")),
        ("default", "2K", "generation", Decimal(".009")),
    ]
    body = {"model": "seedream-5.0-flash", "prompt": "Cup", "resolution": "2k", "aspect_ratio": "9:16"}
    assert validate_request("images/generations", body) == body
    with pytest.raises(ValueError):
        validate_request("images/generations", {**body, "resolution": "4k"})
    with pytest.raises(ValueError):
        validate_request("images/generations", {**body, "n": 2})


def test_seedream_flash_verified_output_is_billed_at_requested_tier():
    import base64
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1088, 1088), "blue").save(buf, format="JPEG")
    body = {"model": "seedream-5.0-flash", "prompt": "Cup", "resolution": "1k", "aspect_ratio": "1:1"}
    assert image_usage(body, {"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}]}) == {"1K": 1}
