import asyncio
import hashlib
import hmac
import os
import stat
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import select
from starlette.background import BackgroundTask

from app.accounts.models import Partner
from app.api.dependencies import DbSession, get_current_partner
from app.inference.private_edit_receipt import STORED_CONTENT, has_marker, result_record
from app.infrastructure.config import get_settings
from app.infrastructure.retry import utc_now
from app.media.models import MediaAsset, PlaygroundUpload
from app.media.playground_inputs import token_for
from app.media.service import result_download_signature
from app.media.storage import MediaStorageError, get_media_storage
from app.providers.base import ProviderAdapterError
from app.providers.models import ProviderAttempt
from app.providers.service import get_partner_provider_adapter

router = APIRouter()


@router.get("/trials/{generation_id}/{expires}/{token}", include_in_schema=False)
async def trial_content(generation_id: str, expires: int, token: str, request: Request, db: DbSession):
    import hmac
    import time

    from app.generations.models import Generation
    from app.telegram.trials import signature

    generation = await db.get(Generation, generation_id)
    if (
        generation is None
        or not (generation.request_payload or {}).get("trial_telegram_id")
        or not int(time.time()) < expires <= int(time.time()) + 86400
        or not hmac.compare_digest(token, signature(generation.id, generation.partner_id, expires))
    ):
        raise HTTPException(404, "content_not_available")
    partner = await db.get(Partner, generation.partner_id)
    if not partner or partner.status != "active":
        raise HTTPException(404, "content_not_available")
    asset = (await db.execute(select(MediaAsset).where(MediaAsset.generation_id == generation.id))).scalar_one_or_none()
    if not asset:
        raise HTTPException(404, "content_not_available")
    response = await read_media_content(asset.id, request, db, partner)
    response.headers.update({"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})
    return response


@router.get("/results/{generation_id}/{expires}/{token}", include_in_schema=False)
async def result_content(generation_id: str, expires: int, token: str, request: Request, db: DbSession):
    from app.generations.models import Generation

    settings = get_settings()
    now = int(time.time())
    generation = await db.get(Generation, generation_id)
    if (
        generation is None
        or has_marker(generation)
        or generation.status != "completed"
        or not now < expires <= now + settings.media_share_link_ttl_seconds + 60
        or len(token) != 64
        or not hmac.compare_digest(token, result_download_signature(generation.id, generation.partner_id, expires))
    ):
        raise HTTPException(404, "content_not_available")
    partner = await db.get(Partner, generation.partner_id)
    if partner is None or partner.status != "active":
        raise HTTPException(404, "content_not_available")
    asset = (
        await db.execute(
            select(MediaAsset).where(
                MediaAsset.generation_id == generation.id,
                MediaAsset.partner_id == partner.id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise HTTPException(404, "content_not_available")
    response = await read_media_content(asset.id, request, db, partner)
    response.headers.update({"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"})
    return response


def _verified_private_image(path, record):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    file = os.fdopen(fd, "rb")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size != record["size_bytes"]:
            raise ValueError("Stored image metadata mismatch")
        digest = hashlib.sha256()
        size = 0
        while chunk := file.read(65536):
            size += len(chunk)
            if size > record["size_bytes"]:
                raise ValueError("Stored image metadata mismatch")
            digest.update(chunk)
        if size != record["size_bytes"] or digest.hexdigest() != record["sha256"]:
            raise ValueError("Stored image integrity mismatch")
        file.seek(0)
        return file
    except BaseException:
        file.close()
        raise


async def _private_image_content(asset, db):
    from app.generations.models import Generation

    generation = await db.get(Generation, asset.generation_id)
    record = result_record(generation, asset) if generation is not None else None
    if not record or get_settings().media_storage_backend != "local":
        raise HTTPException(404, "content_not_available")
    try:
        path = await get_media_storage().local_path(asset.storage_key)
        if path is None:
            raise ValueError("Stored image unavailable")
        verify = asyncio.create_task(asyncio.to_thread(_verified_private_image, path, record))
        try:
            file = await asyncio.shield(verify)
        except asyncio.CancelledError:
            # Descriptor verification owns the file until the worker returns.
            # Do not leak it when the request disconnects during hashing.
            try:
                (await verify).close()
            except (OSError, ValueError):
                pass
            raise
    except (OSError, ValueError, MediaStorageError):
        raise HTTPException(503, "media_asset_missing") from None

    def stream():
        try:
            while chunk := file.read(65536):
                yield chunk
        finally:
            file.close()

    return StreamingResponse(stream(), media_type=record["mime"], headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Length": str(record["size_bytes"]), "Referrer-Policy": "no-referrer",
    }, background=BackgroundTask(file.close))


@router.get("/{asset_id}/content")
async def read_media_content(
    asset_id: str,
    request: Request,
    db: DbSession,
    partner: Partner = Depends(get_current_partner),
) -> StreamingResponse:
    asset = await db.get(MediaAsset, asset_id)
    if asset is None or asset.partner_id != partner.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="media_asset_not_found")
    if asset.provider_content_url == STORED_CONTENT or (asset.storage_key or "").startswith("images/nano-banana-2/"):
        return await _private_image_content(asset, db)
    if asset.status == "stored" and asset.kind == "image" and asset.storage_key:
        storage = get_media_storage()
        if asset.storage_backend != get_settings().media_storage_backend:
            raise HTTPException(503, "media_storage_unavailable")
        path = await storage.local_path(asset.storage_key)
        if path is not None:
            return FileResponse(path, media_type=asset.content_type or "application/octet-stream")
        raise HTTPException(503, "media_asset_missing")
    if asset.status != "provider_ready":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="media_asset_not_ready")

    attempt = (
        await db.execute(
            select(ProviderAttempt).where(
                ProviderAttempt.generation_id == asset.generation_id,
                ProviderAttempt.provider == asset.provider,
            )
        )
    ).scalar_one_or_none()
    adapter = await get_partner_provider_adapter(
        db,
        partner.id,
        asset.provider,
        **({"credential_id": attempt.credential_id} if attempt and attempt.credential_id else {}),
    )
    try:
        provider_stream = await adapter.open_result_stream(
            asset.provider_content_url,
            range_header=request.headers.get("range"),
        )
    except ProviderAdapterError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=exc.public_code,
        ) from exc

    response_headers: dict[str, str] = {}
    if provider_stream.content_length is not None:
        response_headers["Content-Length"] = str(provider_stream.content_length)
    if provider_stream.content_range:
        response_headers["Content-Range"] = provider_stream.content_range
    if provider_stream.accept_ranges:
        response_headers["Accept-Ranges"] = provider_stream.accept_ranges

    return StreamingResponse(
        provider_stream.body,
        status_code=provider_stream.status_code,
        media_type=provider_stream.content_type or asset.content_type or "application/octet-stream",
        headers=response_headers,
    )


@router.api_route("/playground/{asset_id}/{token}", methods=["GET", "HEAD"], include_in_schema=False)
async def input_content(asset_id: str, token: str, db: DbSession):
    if len(asset_id) != 36 or len(token) != 64 or not token.isascii():
        raise HTTPException(404, 'content_not_available')
    asset = await db.scalar(select(PlaygroundUpload).where(
        PlaygroundUpload.id == asset_id, PlaygroundUpload.expires_at > utc_now(),
    ))
    if asset is None or not hmac.compare_digest(token, token_for(asset.id, asset.partner_id)):
        raise HTTPException(404, 'content_not_available')
    content = await db.scalar(select(PlaygroundUpload.content).where(
        PlaygroundUpload.id == asset_id, PlaygroundUpload.expires_at > utc_now(),
    ))
    if content is None:
        raise HTTPException(404, 'content_not_available')
    return Response(content, media_type=asset.content_type, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "attachment", "Referrer-Policy": "no-referrer",
    })
