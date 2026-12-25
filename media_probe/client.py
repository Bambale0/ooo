"""Application-side streaming client. This module never invokes a native parser."""

import asyncio
import hashlib
import io
import math
import re
from typing import BinaryIO

from media_probe.measurement import MAX_INPUT_BYTES, Measurement, ProbeError
from media_probe.protocol import (
    AUDIO_PAD_MAGIC,
    CHUNK_SIZE,
    DEFAULT_SOCKET,
    HEADER,
    MAGIC,
    MAX_AUDIO_BYTES,
    MAX_SECONDS,
    decode_measurement,
    read_message,
)


async def measure_file(
    file: BinaryIO,
    *,
    size_bytes: int,
    sha256: str,
    socket_path: str = DEFAULT_SOCKET,
    timeout_seconds: float = MAX_SECONDS,
) -> Measurement:
    """Send a seekable, read-only staged file; rewind it on success or failure.

    The caller supplies the remaining fetch/check/upload deadline, pins the exact
    subsequently uploaded bytes, and retains ownership of the input file.
    """
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or not 16 <= size_bytes <= MAX_INPUT_BYTES:
        raise ProbeError("resource_limit")
    if not re.fullmatch(r"[a-f0-9]{64}", sha256):
        raise ProbeError("invalid_request")
    if not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= MAX_SECONDS:
        raise ProbeError("timeout")
    writer = None
    try:
        file.seek(0)
        async with asyncio.timeout(timeout_seconds):
            reader, writer = await asyncio.open_unix_connection(socket_path, limit=CHUNK_SIZE)
            writer.write(HEADER.pack(MAGIC, size_bytes, bytes.fromhex(sha256)))
            await writer.drain()
            if await read_message(reader) != {"ready": True}:
                raise ProbeError("invalid_request")
            remaining = size_bytes
            while remaining:
                data = file.read(min(CHUNK_SIZE, remaining))
                if not isinstance(data, bytes) or not data or len(data) > remaining:
                    raise ProbeError("invalid_request")
                remaining -= len(data)
                writer.write(data)
                await writer.drain()
            if file.read(1):
                raise ProbeError("invalid_request")
            return decode_measurement(await read_message(reader), expected_sha256=sha256)
    except TimeoutError as exc:
        raise ProbeError("timeout") from exc
    except (OSError, EOFError, asyncio.IncompleteReadError) as exc:
        raise ProbeError("unavailable") from exc
    finally:
        if writer is not None:
            # One request per connection; all body writes have drained and a
            # successful response has been read. Abort synchronously rather
            # than letting a stalled close extend the caller's total deadline.
            writer.close()
            writer.transport.abort()
        file.seek(0)


async def measure_bytes(
    data: bytes,
    *,
    socket_path: str = DEFAULT_SOCKET,
    timeout_seconds: float = MAX_SECONDS,
) -> Measurement:
    """Convenience for small fixtures; production callers should stream files."""
    return await measure_file(
        io.BytesIO(data),
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        socket_path=socket_path,
        timeout_seconds=timeout_seconds,
    )



async def pad_audio_bytes(
    data: bytes, *, socket_path: str = DEFAULT_SOCKET, timeout_seconds: float = MAX_SECONDS,
) -> bytes:
    """Return original bytes or one sidecar-produced padded WAV, never on error."""
    if not isinstance(data, bytes) or not 16 <= len(data) <= MAX_AUDIO_BYTES:
        raise ProbeError("resource_limit")
    if not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= MAX_SECONDS:
        raise ProbeError("timeout")
    digest = hashlib.sha256(data).hexdigest()
    writer = None
    try:
        async with asyncio.timeout(timeout_seconds):
            reader, writer = await asyncio.open_unix_connection(socket_path, limit=CHUNK_SIZE)
            writer.write(HEADER.pack(AUDIO_PAD_MAGIC, len(data), bytes.fromhex(digest)))
            await writer.drain()
            if await read_message(reader) != {"ready": True}:
                raise ProbeError("invalid_request")
            for offset in range(0, len(data), CHUNK_SIZE):
                writer.write(data[offset:offset + CHUNK_SIZE])
                await writer.drain()
            response = await read_message(reader)
            if response.get("ok") is not True or response.get("input_sha256") != digest:
                raise ProbeError("hash_mismatch")
            size = response.get("size")
            if type(size) is not int:
                raise ProbeError("invalid_request")
            if size == 0 and set(response) == {"ok", "input_sha256", "size"}:
                return data
            if not 44 <= size <= MAX_AUDIO_BYTES or set(response) != {"ok", "input_sha256", "size", "sha256"}:
                raise ProbeError("invalid_request")
            if not isinstance(response["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", response["sha256"]):
                raise ProbeError("invalid_request")
            output = bytearray()
            while len(output) < size:
                output.extend(await reader.readexactly(min(CHUNK_SIZE, size - len(output))))
            if hashlib.sha256(output).hexdigest() != response["sha256"]:
                raise ProbeError("hash_mismatch")
            if output[:4] != b"RIFF" or output[8:12] != b"WAVE":
                raise ProbeError("invalid_media")
            return bytes(output)
    except TimeoutError as exc:
        raise ProbeError("timeout") from exc
    except (OSError, EOFError, asyncio.IncompleteReadError) as exc:
        raise ProbeError("unavailable") from exc
    finally:
        if writer is not None:
            writer.close()
            writer.transport.abort()


async def trim_bytes(data: bytes, *, seconds: int, socket_path: str = DEFAULT_SOCKET) -> bytes:
    """Request a distinct processed copy; never fall back to the full input."""

    from media_probe.protocol import MAX_TRIM_BYTES, TRIM_LENGTH, TRIM_MAGIC, valid_trim_seconds

    if not valid_trim_seconds(seconds) or not 16 <= len(data) <= MAX_TRIM_BYTES:
        raise ProbeError("invalid_request")
    digest = hashlib.sha256(data).hexdigest()
    writer = None
    try:
        async with asyncio.timeout(MAX_SECONDS):
            reader, writer = await asyncio.open_unix_connection(socket_path, limit=CHUNK_SIZE)
            writer.write(HEADER.pack(TRIM_MAGIC, len(data), bytes.fromhex(digest)) + TRIM_LENGTH.pack(seconds))
            await writer.drain()
            if await read_message(reader) != {"ready": True}:
                raise ProbeError("invalid_request")
            for offset in range(0, len(data), CHUNK_SIZE):
                writer.write(data[offset:offset + CHUNK_SIZE])
                await writer.drain()
            result = await read_message(reader)
            size = result.get("size")
            if (set(result) != {"ok", "input_sha256", "sha256", "size"} or result["ok"] is not True
                    or result["input_sha256"] != digest or type(size) is not int or not 16 <= size <= MAX_TRIM_BYTES):
                raise ProbeError("invalid_request")
            output = bytearray()
            while len(output) < size:
                output.extend(await reader.readexactly(min(CHUNK_SIZE, size - len(output))))
            if hashlib.sha256(output).hexdigest() != result["sha256"]:
                raise ProbeError("hash_mismatch")
            return bytes(output)
    except TimeoutError as exc:
        raise ProbeError("timeout") from exc
    except (OSError, EOFError, asyncio.IncompleteReadError) as exc:
        raise ProbeError("unavailable") from exc
    finally:
        if writer is not None:
            writer.close()
            writer.transport.abort()
