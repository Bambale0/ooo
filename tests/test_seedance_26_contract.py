import pytest

from app.contracts.registry import MODELS, validate_request, video_reserve_seconds

MODEL = "seedance-2.6"
BASE = {"model": MODEL, "prompt": "A calm scene", "resolution": "720p"}
IMAGE = {"url": "https://example.com/image.jpg"}
VIDEO = {"url": "https://example.com/clip.mp4"}


def test_seedance_26_native_frames_and_reference_contract():
    framed = {**BASE, "start_image": IMAGE, "end_image": IMAGE, "aspect_ratio": "adaptive"}
    assert validate_request("videos/generations", framed)["end_image"] == IMAGE
    references = {**BASE, "duration": 30, "resolution": "4k", "reference_images": [IMAGE] * 30,
                  "reference_videos": [VIDEO] * 10, "generate_audio": False}
    assert validate_request("videos/generations", references)["reference_videos"] == [VIDEO] * 10
    assert video_reserve_seconds(references) == 60


@pytest.mark.parametrize("changes", [
    {"resolution": "480p"},
    {"draft": True},
    {"duration": -1, "omni_reference_task_type": "edit", "reference_videos": [VIDEO]},
    {"omni_reference_task_type": "extend", "reference_videos": [VIDEO]},
    {"reference_audios": [{"url": "https://example.com/audio.wav"}]},
    {"prompt": "a" * 15001},
    {"prompt": "", "start_image": IMAGE},
    {"generate_audio": "false"},
])
def test_seedance_26_rejects_unsupported_inputs(changes):
    with pytest.raises(ValueError) as exc:
        validate_request("videos/generations", {**BASE, **changes})
    assert str(exc.value) != "unknown_model_contract"


def test_seedance_26_release_is_bound_to_a_reviewed_manifest():
    assert len(MODELS[MODEL]["activation_evidence_sha256_bytes"]) == 32
