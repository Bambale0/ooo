"""Bounded PCM padding of short MP3/WAV, inside the credential-free sidecar."""

import io
import wave
from pathlib import Path

from media_probe.decoder import _document, run_bounded, sha256_file
from media_probe.measurement import ProbeError, integer, require
from media_probe.protocol import MAX_AUDIO_BYTES

WAV_CODECS = "pcm_s16le,pcm_s24le,pcm_s32le,pcm_f32le,pcm_f64le,pcm_u8"
MP3_CODECS = "mp3,mp3float"


def _audio_type(path: Path) -> tuple[str, str]:
    with path.open("rb") as handle:
        prefix = handle.read(16)
    if prefix[:4] == b"RIFF" and prefix[8:12] == b"WAVE":
        return "wav", WAV_CODECS
    if prefix[:3] == b"ID3" or prefix[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"}:
        return "mp3", MP3_CODECS
    raise ProbeError("unsupported_media")


def _options(demuxer: str, codecs: str) -> list[str]:
    return [
        "-v", "error", "-threads", "1", "-err_detect", "explode",
        "-max_alloc", str(64 * 1024 * 1024), "-max_samples", "1048576",
        "-protocol_whitelist", "file", "-format_whitelist", demuxer,
        "-codec_whitelist", codecs, "-f", demuxer,
    ]


async def pad_audio_file(path: Path, *, expected_sha256: str) -> bytes | None:
    """Return None for unchanged >=2s audio, padded WAV for a short clip.

    Metadata is only used to constrain decoding. Duration is counted from all
    decoded PCM frames, not a possibly false container duration. Original bytes
    are never modified. The subprocess cannot write files or access a network.
    """
    if not 16 <= path.stat().st_size <= MAX_AUDIO_BYTES:  # noqa: ASYNC240
        raise ProbeError("resource_limit")
    demuxer, codecs = _audio_type(path)
    require(sha256_file(path) == expected_sha256, "hash_mismatch")
    options = _options(demuxer, codecs)
    doc = _document(await run_bounded([
        "/usr/bin/ffprobe", *options, "-show_streams", "-show_entries",
        "stream=codec_type,codec_name,sample_rate,channels",
        "-of", "json", "-i", str(path),
    ], stdout_limit=32 * 1024))
    try:
        streams = doc["streams"]
        require(isinstance(streams, list) and len(streams) == 1, "unsupported_media")
        stream = streams[0]
        require(stream["codec_type"] == "audio" and stream["codec_name"] in codecs.split(","), "unsupported_media")
        rate = integer(stream["sample_rate"], minimum=8000, maximum=96000)
        channels = integer(stream["channels"], minimum=1, maximum=2)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ProbeError("invalid_media") from exc
    # Bound decoded PCM to the provider's 45s limit (plus one frame to detect
    # overflow). No -t or truncation: an oversized input fails before billing.
    stride = channels * 2
    pcm = await run_bounded([
        "/usr/bin/ffmpeg", *options, "-nostdin", "-xerror", "-i", str(path),
        "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
        "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1",
    ], stdout_limit=(45 * rate + 1) * stride)
    require(bool(pcm) and len(pcm) % stride == 0, "decode_failed")
    frames = len(pcm) // stride
    require(frames <= 45 * rate, "resource_limit")
    require(sha256_file(path) == expected_sha256, "hash_mismatch")
    if frames >= 2 * rate:
        return None
    target = (12 * rate + 4) // 5  # ceil(2.4 seconds) without float
    output = io.BytesIO()
    with wave.open(output, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm + bytes((target - frames) * stride))
    return output.getvalue()
