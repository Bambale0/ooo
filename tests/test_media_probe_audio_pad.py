"""Synthetic audio-only fixtures; no customer media or provider requests."""

import asyncio
import hashlib
import io
import os
import subprocess
import wave

import pytest

from media_probe.measurement import ProbeError


def wav(seconds, *, rate=16000, channels=1):
    frames = int(seconds * rate)
    samples = b"\x00\x10" * frames * channels
    output = io.BytesIO()
    with wave.open(output, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples)
    return output.getvalue(), samples


@pytest.mark.skipif(os.environ.get("MEDIA_PROBE_RUN_AUDIO_PAD_TESTS") != "1", reason="Native synthetic decoder gate")
@pytest.mark.parametrize("seconds", [0.8, 1.88, 2.4])
async def test_real_wav_audio_pad(tmp_path, seconds):
    from media_probe.audio_pad import pad_audio_file

    data, samples = wav(seconds)
    p = tmp_path / "input"
    p.write_bytes(data)
    result = await pad_audio_file(p, expected_sha256=hashlib.sha256(data).hexdigest())
    assert p.read_bytes() == data
    if seconds >= 2:
        assert result is None
        return
    with wave.open(io.BytesIO(result), "rb") as w:
        assert w.getnframes() == 38400
        assert w.getframerate() == 16000
        decoded = w.readframes(w.getnframes())
    assert decoded.startswith(samples)
    assert not any(decoded[len(samples):])


@pytest.mark.skipif(os.environ.get("MEDIA_PROBE_RUN_AUDIO_PAD_TESTS") != "1", reason="Native synthetic decoder gate")
async def test_real_mp3_pad_preserves_decoded_samples(tmp_path):
    from media_probe.audio_pad import pad_audio_file

    original, _ = wav(1.15, rate=44100)
    source = tmp_path / "src.wav"
    source.write_bytes(original)
    mp3 = tmp_path / "src.mp3"
    await asyncio.to_thread(
        subprocess.run, ["ffmpeg", "-v", "error", "-y", "-i", str(source), "-c:a", "libmp3lame", str(mp3)],
        check=True,
    )
    data = mp3.read_bytes()
    expected = await asyncio.to_thread(subprocess.check_output,
        ["ffmpeg", "-v", "error", "-i", str(mp3), "-c:a", "pcm_s16le", "-f", "s16le", "-"]
    )
    result = await pad_audio_file(mp3, expected_sha256=hashlib.sha256(data).hexdigest())
    with wave.open(io.BytesIO(result), "rb") as w:
        assert w.getnframes() == 105840 and w.getframerate() == 44100
        decoded = w.readframes(w.getnframes())
    assert decoded.startswith(expected)
    assert not any(decoded[len(expected):])
    assert mp3.read_bytes() == data


async def test_invalid_input_rejected_without_native_decode(tmp_path):
    from media_probe.audio_pad import pad_audio_file

    p = tmp_path / "unknown"
    p.write_bytes(b"not audio" * 100)
    with pytest.raises(ProbeError, match="unsupported_media"):
        await pad_audio_file(p, expected_sha256=hashlib.sha256(p.read_bytes()).hexdigest())


async def test_audio_socket_round_trip_and_unchanged_response(tmp_path, monkeypatch):
    from media_probe.client import pad_audio_bytes
    from media_probe.server import ProbeServer
    from tests.test_media_probe_memory_transport import MemoryWriter

    data, _ = wav(1.0)
    padded, _ = wav(2.4)

    async def pad(path, *, expected_sha256):
        assert path.read_bytes() == data
        assert expected_sha256 == hashlib.sha256(data).hexdigest()
        return padded

    server = ProbeServer(socket_path=tmp_path / "probe.sock", work_root=tmp_path / "jobs", audio_padder=pad)
    server.work_root.mkdir(mode=0o700)

    async def connect(*args, **kwargs):
        server_reader, client_reader = asyncio.StreamReader(), asyncio.StreamReader()
        server._connect(server_reader, MemoryWriter(client_reader))
        return client_reader, MemoryWriter(server_reader)

    monkeypatch.setattr(asyncio, "open_unix_connection", connect)
    try:
        assert await pad_audio_bytes(data, socket_path=str(server.socket_path)) == padded
        async def unchanged(*args, **kwargs):
            return None
        # The previous connection is closed before the next request.
        async with asyncio.timeout(1):
            if server.active:
                await server.active
        server.audio_padder = unchanged
        assert await pad_audio_bytes(data, socket_path=str(server.socket_path)) == data
        assert not list(server.work_root.iterdir())
    finally:
        await server.close()


@pytest.mark.skipif(os.environ.get("MEDIA_PROBE_RUN_AUDIO_PAD_TESTS") != "1", reason="Native synthetic decoder gate")
async def test_long_audio_rejected_not_truncated(tmp_path):
    from media_probe.audio_pad import pad_audio_file

    data, _ = wav(46)
    path = tmp_path / "input"
    path.write_bytes(data)
    with pytest.raises(ProbeError, match="resource_limit"):
        await pad_audio_file(path, expected_sha256=hashlib.sha256(data).hexdigest())
    assert path.read_bytes() == data
