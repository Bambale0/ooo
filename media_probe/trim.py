"""Private bounded tail-cut operation, isolated from application credentials.

Uses the same write-denied native subprocess and fixed local input policy as
measurement. Output is a bounded fragmented MP4 on stdout, never a file write
by the decoder. Measurement/financial contracts remain unchanged.
"""

from pathlib import Path

from media_probe.container_policy import inspect_edit_policy
from media_probe.decoder import _document, input_options, run_bounded, sha256_file, sniff_content_type
from media_probe.measurement import MAX_PIXELS, ProbeError, integer, rational, require
from media_probe.protocol import MAX_TRIM_BYTES, valid_trim_seconds

METADATA = (
    "stream=index,codec_type,codec_name,width,height,r_frame_rate,start_time,duration_ts,time_base,"
    "channels,sample_rate:stream_disposition=attached_pic:format=duration,start_time,size"
)


async def metadata(path: Path) -> dict:
    return _document(await run_bounded([
        "/usr/bin/ffprobe", *input_options(), "-show_streams", "-show_format", "-show_entries", METADATA,
        "-of", "json", "-i", str(path),
    ], stdout_limit=32 * 1024))


def duration_from(document: dict, *, source: bool):
    try:
        streams = document["streams"]
        require(isinstance(streams, list) and 1 <= len(streams) <= 2, "unsupported_media")
        video = [s for s in streams if s["codec_type"] == "video"]
        audio = [s for s in streams if s["codec_type"] == "audio"]
        require(len(video) == 1 and len(audio) <= 1 and len(video) + len(audio) == len(streams), "unsupported_media")
        v = video[0]
        require(v["codec_name"] == "h264" and not v.get("disposition", {}).get("attached_pic"), "unsupported_media")
        width, height = (integer(v[k], minimum=16, maximum=4096) for k in ("width", "height"))
        require(width * height <= MAX_PIXELS, "resource_limit")
        fps = rational(v["r_frame_rate"])
        require(1 <= fps <= 60, "unsupported_media")
        if audio:
            a = audio[0]
            require(a["codec_name"] == "aac" and integer(a["channels"], minimum=1, maximum=2) <= 2,
                    "unsupported_media")
            require(integer(a["sample_rate"]) in {32000, 44100, 48000}, "unsupported_media")
        duration = integer(v["duration_ts"], minimum=1) * rational(v["time_base"])
        require(0 < duration <= 300, "resource_limit")
        if source:
            require(rational(v["start_time"]) == 0 and rational(document["format"]["start_time"]) == 0)
        return duration, fps, bool(audio)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ProbeError("invalid_media") from exc


async def trim_file(path: Path, *, expected_sha256: str, seconds: int) -> bytes:
    if not valid_trim_seconds(seconds) or not 16 <= path.stat().st_size <= MAX_TRIM_BYTES:  # noqa: ASYNC240 - bounded single-job private tmpfs
        raise ProbeError("resource_limit")
    sniff_content_type(path)
    inspect_edit_policy(path)
    if sha256_file(path) != expected_sha256:
        raise ProbeError("hash_mismatch")
    source = await metadata(path)
    duration, _, has_audio = duration_from(source, source=True)
    if duration < seconds:
        raise ProbeError("trim_too_short")
    # Accurate decoded seek (not stream copy/keyframe approximation). Never seek
    # according to chat metadata or arbitrary user-supplied FFmpeg options.
    start = duration - seconds
    data = await run_bounded([
        "/usr/bin/ffmpeg", *input_options(), "-nostdin", "-xerror", "-ss", f"{float(start):.9f}",
        "-i", str(path), "-t", str(seconds), "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
        "-map_chapters", "-1", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-threads", "1", "-bf", "0", "-c:a", "aac", "-b:a", "128k", "-movflags",
        "frag_keyframe+empty_moov+default_base_moof", "-brand", "isom", "-f", "mp4", "pipe:1",
    ], stdout_limit=MAX_TRIM_BYTES)
    # Only the trusted isolated broker may write its private tmpfs. Verify the
    # result using the same read-only parser, then delete it with the job dir.
    output = path.with_name("trimmed.mp4")
    with output.open("xb") as handle:
        handle.write(data)
    output.chmod(0o400)
    sniff_content_type(output)
    actual, fps, output_audio = duration_from(await metadata(output), source=False)
    require(abs(actual - seconds) <= max(1 / fps, rational("0.10")) and output_audio == has_audio,
            "inconsistent_timing")
    require(sha256_file(path) == expected_sha256, "hash_mismatch")
    return data
