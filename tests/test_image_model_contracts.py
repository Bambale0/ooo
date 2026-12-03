import pytest

from app.contracts.registry import validate_request


@pytest.mark.parametrize("resolution", ["1k", "2k", "4k"])
@pytest.mark.parametrize("ratio", ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "21:9"])
def test_nano_pro_accepts_all_documented_frames_and_four_outputs(resolution, ratio):
    body = {
        "model": "nano-banana-pro",
        "prompt": "A ceramic cup",
        "resolution": resolution,
        "aspect_ratio": ratio,
        "n": 4,
        "response_format": "b64_json",
    }
    assert validate_request("images/generations", body) == body


@pytest.mark.parametrize("reference_count", [1, 14])
def test_nano_pro_json_edits_preserve_references(reference_count):
    body = {
        "model": "nano-banana-pro",
        "prompt": "Combine these objects",
        "images": [{"image_url": f"https://example.org/reference-{i}.jpg"} for i in range(reference_count)],
        "resolution": "4k",
        "aspect_ratio": "21:9",
    }
    assert validate_request("images/edits", body) == body


@pytest.mark.parametrize(
    "controls",
    [
        {"images": [{"image_url": "https://example.org/reference.jpg"}] * 15},
        {"images": []},
        {"n": 5},
        {"n": 0},
        {"n": True},
        {"resolution": "8k"},
        {"aspect_ratio": "2:1"},
        {"response_format": "url"},
    ],
)
def test_nano_pro_rejects_unsupported_controls(controls):
    with pytest.raises(ValueError):
        validate_request("images/edits", {"model": "nano-banana-pro", "prompt": "Edit", **controls})


@pytest.mark.parametrize(
    "model",
    ["nano-banana-2", "nano-banana-2-lite"],
)
@pytest.mark.parametrize(
    "controls",
    [
        {"aspect_ratio": "21:9"},
        {"images": [{"image_url": "https://example.org/reference.jpg"}] * 4},
    ],
)
def test_nano_pro_expansion_does_not_change_other_nano_contracts(model, controls):
    with pytest.raises(ValueError):
        validate_request("images/edits", {"model": model, "prompt": "Edit", **controls})


@pytest.mark.parametrize("resolution", ["1k", "2k", "4k"])
def test_nano_banana_2_serves_every_reviewed_resolution(resolution):
    """4K was confirmed against the provider on 2026-09-30; the contract must keep it.

    Resolutions come from the reviewed tiers, so a model advertised without a tier
    cannot be offered and one advertised with it cannot be silently withheld.
    """
    body = validate_request(
        "images/generations", {"model": "nano-banana-2", "prompt": "A lighthouse", "resolution": resolution}
    )
    assert body["resolution"] == resolution


@pytest.mark.parametrize("protocol", ["images/generations", "images/edits"])
@pytest.mark.parametrize("resolution", ["2k", "2K", "4k", "4K"])
def test_nano_banana_2_lite_rejects_unsupported_resolutions(protocol, resolution):
    with pytest.raises(ValueError, match="unsupported_resolution"):
        validate_request(
            protocol, {"model": "nano-banana-2-lite", "prompt": "A lighthouse", "resolution": resolution}
        )


@pytest.mark.parametrize("size", ["1024x1024", "1440x1920", "3840x2160"])
def test_sunburst_keeps_documented_sizes_and_maximum_batch_and_references(size):
    body = {
        "model": "gpt-image-2.5-sunburst",
        "prompt": "Combine these objects",
        "images": [{"image_url": f"https://example.org/reference-{i}.jpg"} for i in range(16)],
        "size": size,
        "n": 7,
        "quality": "high",
        "response_format": "b64_json",
    }
    assert validate_request("images/edits", body) == body


@pytest.mark.parametrize("controls", [{"n": 8}, {"images": [{"image_url": "https://example.org/x.jpg"}] * 17}])
def test_sunburst_rejects_more_than_seven_results_or_sixteen_references(controls):
    with pytest.raises(ValueError):
        validate_request("images/edits", {"model": "gpt-image-2.5-sunburst", "prompt": "Edit", **controls})


@pytest.mark.parametrize("protocol", ["images/generations", "images/edits"])
@pytest.mark.parametrize("resolution", ["1k", "1K"])
def test_nano_banana_2_lite_preserves_supported_reference_requests(protocol, resolution):
    body = {
        "model": "nano-banana-2-lite",
        "prompt": "Preserve the reference object",
        "resolution": resolution,
        "images": [{"image_url": "https://example.org/reference.jpg"}],
        "n": 1,
    }
    assert validate_request(protocol, body) == body



@pytest.mark.parametrize("size", ["1024x1024", "1440x1920", "3840x2160"])
@pytest.mark.parametrize("protocol", ["images/generations", "images/edits"])
def test_flare_reviewed_pixel_size_and_wire_shape(size, protocol):
    body = {"model": "gpt-image-2.5-flare", "prompt": "A cup", "size": size,
            "quality": "low", "n": 1, "response_format": "b64_json"}
    if protocol == "images/edits":
        body["images"] = [{"image_url": "https://example.org/reference.png"}]
    assert validate_request(protocol, body) == body


@pytest.mark.parametrize("invalid", [
    {"resolution": "4K"}, {"size": "4K"}, {"size": "4096x4096"},
    {"quality": "xhigh"}, {"n": 8}, {"images": [{"image_url": "https://example.org/reference.png"}]},
])
def test_flare_rejects_unreviewed_generation_controls(invalid):
    with pytest.raises(ValueError):
        validate_request("images/generations", {"model": "gpt-image-2.5-flare", "prompt": "test", **invalid})
