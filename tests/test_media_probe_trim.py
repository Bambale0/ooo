"""Synthetic tail cut: actual native processing, no customer files or paid calls."""

import hashlib
import os
import shutil
import subprocess

import pytest

from media_probe.measurement import ProbeError
from media_probe.trim import duration_from, metadata, trim_file


@pytest.mark.skipif(
    os.getenv("MEDIA_PROBE_RUN_TRIM_TESTS") != "1" or not shutil.which("ffmpeg"),
    reason="Requires the pinned-compatible native FFmpeg runtime; container smoke exercises production image",
)
async def test_last_14_seconds_are_blue_and_preserve_audio(tmp_path):
    source = tmp_path / "input.mp4"
    subprocess.run([  # noqa: ASYNC221 - synthetic fixture only
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x64:r=25:d=6",
        "-f", "lavfi", "-i", "color=blue:s=64x64:r=25:d=14", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a", "-t", "20",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-y", str(source),
    ], check=True, timeout=15)
    original = source.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    with pytest.raises(ProbeError, match="trim_too_short"):
        await trim_file(source, expected_sha256=digest, seconds=21)
    result = await trim_file(source, expected_sha256=digest, seconds=14)
    assert source.read_bytes() == original
    output = tmp_path / "result.mp4"
    output.write_bytes(result)
    duration, _, audio = duration_from(await metadata(output), source=False)
    assert abs(duration - 14) <= 0.1 and audio
    pixel = subprocess.check_output([  # noqa: ASYNC221 - synthetic fixture only
        "ffmpeg", "-v", "error", "-i", str(output), "-vf", "scale=1:1", "-frames:v", "1",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ], timeout=15)
    assert pixel[2] > 200 and pixel[0] < 30
