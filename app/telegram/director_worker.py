"""One-shot private director jobs using the existing native inference queue/accounting."""

import asyncio
import base64
import io
import json
import logging
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from aiogram.types import BufferedInputFile
from fastapi import Request
from sqlalchemy import select

from app.accounts.models import ApiKey, Partner
from app.api.dependencies import PartnerAuth
from app.dashboard.playground import _estimate
from app.generations.models import Generation
from app.inference.replay import replay_response
from app.inference.router import inference
from app.infrastructure.config import get_settings
from app.infrastructure.database import SessionLocal
from app.infrastructure.retry import utc_now
from app.media.models import PlaygroundUpload
from app.media.playground_inputs import RUN_TTL, asset_url, check_inputs, detected_type
from app.media.service import build_result_download_url
from app.telegram.director import MAX_FILE, allowed, asset_for, build_body, reference_key, trim_enabled
from app.telegram.models import DirectorAsset, DirectorRun
from media_probe.client import pad_audio_bytes, trim_bytes
from media_probe.measurement import ProbeError

logger = logging.getLogger(__name__)
TERMINAL = {"completed", "failed", "cancelled", "timeout"}


def idem(run_id):
    return "director:" + run_id


class LimitedBuffer(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_FILE:
            raise ValueError("telegram_file_too_large")
        return super().write(data)


async def active_owner(db, run, *, require_enabled=True):
    return (
        await db.scalar(
            select(Partner).where(
                Partner.id == run.partner_id,
                Partner.telegram_id == run.telegram_id,
                Partner.status == "active",
            )
        )
        if not require_enabled or allowed(run.telegram_id)
        else None
    )


async def generation_for(db, run):
    return await db.scalar(
        select(Generation).where(
            Generation.partner_id == run.partner_id,
            Generation.idempotency_key == idem(run.id),
        )
    )


async def claim(db):
    run = await db.scalar(
        select(DirectorRun)
        .where(DirectorRun.status == "queued")
        .order_by(DirectorRun.created_at, DirectorRun.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if run is None:
        return None
    run.status = "working"
    run.claimed_at = utc_now()
    await db.commit()
    return run


class AudioPreparationError(ValueError):
    pass


async def prepare_audio(content: bytes) -> bytes:
    socket = get_settings().media_probe_socket
    if not socket:
        raise AudioPreparationError("audio_probe_unavailable")
    # Busy means the isolated checker never started reading a body. Retry only
    # this definitive pre-admission condition within a short local budget.
    for attempt in range(4):
        try:
            return await pad_audio_bytes(content, socket_path=socket)
        except ProbeError as exc:
            if exc.code != "busy" or attempt == 3:
                raise AudioPreparationError("audio_probe_failed") from exc
            await asyncio.sleep(1 + attempt)
    raise AudioPreparationError("audio_probe_failed")


async def materialize(bot, db, run):
    urls = {}
    for ref in run.snapshot["refs"]:
        key = reference_key(ref)
        if key in urls:
            continue
        asset = await asset_for(db, run.partner_id, run.telegram_id, ref["id"])
        if asset is None or asset.kind != ref["kind"]:
            raise ValueError("reference_unavailable")
        if asset.byte_size is not None and asset.byte_size > MAX_FILE:
            raise ValueError("telegram_file_too_large")
        # Telegram file identifiers stay server-side; never expose a bot token in a URL.
        with LimitedBuffer() as dest:
            await bot.download(asset.file_id, destination=dest, timeout=60)
            content = dest.getvalue()
        mime = detected_type(content)
        if not mime or mime.split("/", 1)[0] != asset.kind:
            raise ValueError("reference_type_not_supported")
        if asset.kind == "audio" and run.snapshot.get("audio_pad") is True:
            content = await prepare_audio(content)
            mime = detected_type(content)
            if mime not in {"audio/mpeg", "audio/wav"}:
                raise AudioPreparationError("audio_probe_invalid_result")
        if ref.get("tail_seconds") is not None:
            socket = get_settings().media_probe_socket
            if not trim_enabled() or not socket:
                raise ProbeError("unavailable")
            content = await trim_bytes(content, seconds=ref["tail_seconds"], socket_path=socket)
            mime = detected_type(content)
            if mime != "video/mp4":
                raise ProbeError("invalid_media")
        temporary = PlaygroundUpload(
            partner_id=run.partner_id, content=content, content_type=mime, expires_at=utc_now() + RUN_TTL
        )
        db.add(temporary)
        await db.flush()
        urls[key] = asset_url(temporary)
        # Persist only short-lived media, one file at a time; no large in-memory batch.
        await db.commit()
    return urls


async def native_submit(db, run, partner, key, protocol, body):
    wire = json.dumps(body).encode()
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/" + protocol,
        "headers": [(b"content-type", b"application/json"), (b"idempotency-key", idem(run.id).encode())],
    }

    async def receive():
        return {"type": "http.request", "body": wire, "more_body": False}

    return await inference(
        protocol,
        Request(scope, receive),
        db,
        PartnerAuth(
            partner=partner,
            api_key=key,
            request_origin="playground",
        ),
    )


async def process_claimed(bot, run_id):
    # A queue entry is confirmed only once. Never submit twice, even if the worker
    # or the connection is lost. The generation idempotency key is durable.
    async with SessionLocal() as db:
        run = await db.get(DirectorRun, run_id)
        if run is None or run.status != "working":
            return
        started = False
        failure_text = None
        try:
            partner = await active_owner(db, run)
            key = await db.scalar(
                select(ApiKey).where(
                    ApiKey.id == run.api_key_id,
                    ApiKey.partner_id == run.partner_id,
                    ApiKey.is_active.is_(True),
                    ApiKey.webhook_url.is_(None),
                )
            )
            if partner is None or key is None:
                raise ValueError("owner_or_key_unavailable")
            # Refuse stale quotes; never accept an increased estimate silently.
            snapshot = run.snapshot
            urls = await materialize(bot, db, run)
            protocol, body = build_body(
                snapshot["kind"],
                snapshot.get("request_prompt", snapshot["prompt"]),
                snapshot["settings"],
                snapshot["refs"],
                urls,
            )
            partner = await active_owner(db, run)
            key = await db.scalar(
                select(ApiKey).where(
                    ApiKey.id == run.api_key_id,
                    ApiKey.partner_id == run.partner_id,
                    ApiKey.is_active.is_(True),
                    ApiKey.webhook_url.is_(None),
                )
            )
            if partner is None or key is None:
                raise ValueError("owner_or_key_unavailable")
            amount = Decimal(await _estimate(db, partner, SimpleNamespace(protocol=protocol, body=body)))
            if amount != run.estimate_rub:
                raise ValueError("quote_changed")
            await check_inputs(db, run.partner_id, body, video=protocol == "videos/generations")
            started = True
            response = await native_submit(db, run, partner, key, protocol, body)
            if response.status_code >= 400:
                failure_text = "Не удалось запустить генерацию. Проверьте баланс и настройки."
        except Exception as exc:
            logger.warning("director_run_error", extra={"error_type": type(exc).__name__})
            await db.rollback()
            run = await db.get(DirectorRun, run_id)
            if run is None:
                return
            failure_text = (
                "Не удалось подготовить аудиореференс. Проверьте MP3/WAV до 45 секунд "
                "или попробуйте позже. Списания нет."
                if isinstance(exc, AudioPreparationError)
                else "Не удалось подготовить сцену. Проверьте файлы, цену и баланс."
            )
            if isinstance(exc, ProbeError) and not started:
                failure_text = ("Видеореференс короче выбранного фрагмента. Укажите меньше секунд."
                                if exc.code == "trim_too_short" else
                                "Не удалось обрезать видеореференс. Проверьте файл или выберите другой фрагмент.")
                failure_text += " Генерация не запускалась, списания нет."
        gen = await generation_for(db, run)
        if gen:
            run.generation_id, run.status = gen.id, "submitted"
        else:
            run.status = "unknown" if started and failure_text is None else "failed"
            if started and failure_text:
                # The native handler may have lost its response before a confirmed admission.
                # No replay is attempted; exact ledger lookup above is the only recovery.
                run.status = "unknown"
        await db.commit()
        if not gen and await active_owner(db, run):
            await bot.send_message(int(run.telegram_id), failure_text or "Запуск не подтверждён. Автоповтора нет.")


async def send_completed(bot, db, run, gen):
    kind = run.snapshot["kind"]
    title = run.snapshot["name"]
    telegram_id = int(run.telegram_id)
    charge = gen.actual_charge_rub if gen.actual_charge_rub is not None else "уточняется"
    caption = f"✅ {title}\nГотово. Списание: {charge} ₽"
    if kind == "image":
        response = await replay_response(db, gen)
        if response is None or response.status_code != 200:
            # Result is preserved by native storage when available; offer authenticated signed download.
            url, _ = build_result_download_url(gen)
            await bot.send_message(telegram_id, caption + "\n" + url)
            return
        media = json.loads(response.body)["data"][0]["b64_json"]
        content = base64.b64decode(media, validate=True)
        mime = detected_type(content)
        extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get(mime, "img")
        sent = await bot.send_document(
            telegram_id, BufferedInputFile(content, filename="reference." + extension), caption=caption
        )
        if sent.document and len(content) <= MAX_FILE:
            db.add(
                DirectorAsset(
                    partner_id=run.partner_id,
                    telegram_id=run.telegram_id,
                    name=title,
                    kind="image",
                    file_id=sent.document.file_id,
                    telegram_media="document",
                    byte_size=len(content),
                    source_generation_id=gen.id,
                )
            )
    else:
        url, _ = build_result_download_url(gen)
        # Telegram may reject remote files that exceed its limits. The same signed
        # download remains available to the owner rather than losing a paid result.
        try:
            sent = await bot.send_video(telegram_id, url, caption=caption, request_timeout=60)
        except Exception as exc:
            logger.warning("director_video_send_fallback", extra={"error_type": type(exc).__name__})
            await bot.send_message(telegram_id, caption + "\nСкачать видео: " + url)
        else:
            if sent.video and sent.video.file_size is not None and sent.video.file_size <= MAX_FILE:
                db.add(
                    DirectorAsset(
                        partner_id=run.partner_id,
                        telegram_id=run.telegram_id,
                        name=title,
                        kind="video",
                        file_id=sent.video.file_id,
                        telegram_media="video",
                        byte_size=sent.video.file_size,
                        source_generation_id=gen.id,
                    )
                )


async def recover_and_deliver(bot):
    async with SessionLocal() as db:
        stale = utc_now() - timedelta(seconds=get_settings().native_request_timeout_seconds + 3600)
        rows = (
            await db.scalars(
                select(DirectorRun)
                .where(DirectorRun.status == "working", DirectorRun.claimed_at < stale)
                .limit(10)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in rows:
            gen = await generation_for(db, row)
            row.status = "submitted" if gen else "unknown"
            row.generation_id = gen.id if gen else None
        await db.commit()
        # Claim only terminal results. Pending early generations can't starve later ones.
        rows = (
            await db.execute(
                select(DirectorRun, Generation)
                .join(
                    Generation,
                    (Generation.id == DirectorRun.generation_id) & (Generation.partner_id == DirectorRun.partner_id),
                )
                .where(DirectorRun.status == "submitted", Generation.status.in_(TERMINAL))
                .order_by(DirectorRun.created_at)
                .limit(3)
                .with_for_update(skip_locked=True, of=DirectorRun)
            )
        ).all()
        for run, gen in rows:
            if not await active_owner(db, run, require_enabled=False):
                run.status = "delivery_failed"
                continue
            try:
                if gen.status == "completed":
                    await send_completed(bot, db, run, gen)
                    run.status = "done"
                else:
                    await bot.send_message(
                        int(run.telegram_id),
                        f"Сцена «{run.snapshot['name']}» не готова. "
                        "Проверьте статус генерации в истории. Автоповтора нет.",
                    )
                    run.status = "failed"
                run.delivered_at = utc_now()
            except Exception as exc:
                logger.warning("director_result_delivery_failed", extra={"error_type": type(exc).__name__})
                run.status = "delivery_failed"
        await db.commit()


async def submission_loop(bot):
    while True:
        try:
            async with SessionLocal() as db:
                run = await claim(db)
                run_id = run.id if run else None
            if run_id:
                await process_claimed(bot, run_id)
        except Exception as exc:
            logger.warning("director_iteration_failed", extra={"error_type": type(exc).__name__})
        await asyncio.sleep(3)


async def delivery_loop(bot):
    while True:
        try:
            await recover_and_deliver(bot)
        except Exception as exc:
            logger.warning("director_delivery_iteration_failed", extra={"error_type": type(exc).__name__})
        await asyncio.sleep(3)


async def director_loop(bot):
    async with asyncio.TaskGroup() as group:
        group.create_task(submission_loop(bot))
        group.create_task(delivery_loop(bot))
