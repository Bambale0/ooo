"""Private campaign attachment storage; no client-supplied filesystem keys."""

import asyncio
import os
import shutil
import tempfile
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from PIL import Image

from app.infrastructure.config import get_settings
from app.media.storage import MediaStorageError, S3MediaStorage

IMAGE_TYPES = {"JPEG": ("image/jpeg", ".jpg"), "PNG": ("image/png", ".png"), "WEBP": ("image/webp", ".webp")}
OFFICE_TYPES = {
    "word/document.xml": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
    "xl/workbook.xml": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
}


def inspect_file(source, filename: str, *, max_bytes: int):
    source.seek(0, 2)
    size = source.tell()
    if not 0 < size <= max_bytes:
        raise ValueError("attachment_size")
    source.seek(0)
    head = source.read(32)
    source.seek(0)
    if head.startswith(b"%PDF-"):
        mime, suffix = "application/pdf", ".pdf"
    elif head[4:8] == b"ftyp" and len(head) >= 16:
        mime, suffix = "video/mp4", ".mp4"
    elif head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(source) as archive:
                members = archive.infolist()
                names = {m.filename for m in members}
                if (
                    len(members) > 2000
                    or sum(m.file_size for m in members) > max_bytes * 10
                    or any("vbaproject" in n.lower() or n.lower().endswith(".exe") for n in names)
                    or "[Content_Types].xml" not in names
                ):
                    raise ValueError("attachment_type")
                matches = [v for k, v in OFFICE_TYPES.items() if k in names]
                if len(matches) != 1:
                    raise ValueError("attachment_type")
                mime, suffix = matches[0]
        except (zipfile.BadZipFile, OSError) as exc:
            raise ValueError("attachment_type") from exc
    else:
        try:
            with Image.open(source) as image:
                if image.format not in IMAGE_TYPES or image.width * image.height > 48_000_000:
                    raise ValueError("attachment_type")
                mime, suffix = IMAGE_TYPES[image.format]
                image.verify()
        except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
            raise ValueError("attachment_type") from exc
    source.seek(0)
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = Path(filename).stem
    stem = "".join(c for c in stem if c.isalnum() or c in " _-.").strip(" .")[:100]
    return (stem or "attachment") + suffix, mime, size


def _key(attachment_id: str) -> str:
    return "broadcasts/" + str(UUID(attachment_id))


def _local(attachment_id: str) -> Path:
    return Path(get_settings().broadcast_storage_dir) / _key(attachment_id)


def _private_s3() -> S3MediaStorage:
    settings = get_settings()
    bucket = settings.broadcast_s3_bucket
    if not bucket or bucket == settings.s3_bucket:
        raise MediaStorageError("A separate private BROADCAST_S3_BUCKET is required")
    return S3MediaStorage(settings, bucket=bucket)


async def store(attachment_id: str, source, mime: str) -> None:
    def write():
        source.seek(0)
        if get_settings().broadcast_storage_backend == "s3":
            backend = _private_s3()
            backend.client.upload_fileobj(
                source, backend.bucket, _key(attachment_id),
                ExtraArgs={"ContentType": mime, "CacheControl": "private, no-store"},
            )
            return
        path = _local(attachment_id)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, name = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)

    await asyncio.to_thread(write)


@asynccontextmanager
async def materialize(attachment_id: str):
    if get_settings().broadcast_storage_backend != "s3":
        yield _local(attachment_id)
        return
    fd, name = tempfile.mkstemp()
    os.close(fd)
    path = Path(name)
    try:
        def download():
            backend = _private_s3()
            backend.client.download_file(backend.bucket, _key(attachment_id), str(path))

        await asyncio.to_thread(download)
        yield path
    finally:
        await asyncio.to_thread(path.unlink, missing_ok=True)
