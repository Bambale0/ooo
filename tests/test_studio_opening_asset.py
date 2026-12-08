"""Release gate: the studio opening must be the exact owner-supplied binary."""
from hashlib import sha256
from pathlib import Path


def test_studio_opening_is_original_owner_asset():
    asset = Path(__file__).resolve().parents[1] / "app/api/static/studio-opening.mp4"
    assert asset.is_file(), "Commit the original owner-uploaded studio-opening.mp4; no substitute allowed"
    assert asset.stat().st_size == 12_205_718
    assert sha256(asset.read_bytes()).hexdigest() == (
        "6705c69269321a7e98f51bcad4865e26ddd796b41dc484cece0895bda72539f3"
    )
