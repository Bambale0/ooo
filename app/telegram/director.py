"""Private, durable director workspace; native models and existing billing only."""

from collections import Counter
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import select, update

from app.accounts.models import ApiKey
from app.contracts.registry import (
    image_reference_limit,
    nano_aspect_ratios,
    validate_request,
    video_aspect_ratios,
    video_reference_limits,
)
from app.dashboard.playground import _estimate
from app.infrastructure.config import get_settings
from app.infrastructure.retry import utc_now
from app.telegram.models import DirectorAsset, DirectorRun, DirectorScene
from app.telegram.service import is_admin, partner_for
from app.telegram.ui import keyboard, show

MAX_FILE = 20 * 1024 * 1024  # Telegram Bot API download limit, not a model quota.
PAGE = 8
LABEL = {"image": "Image", "video": "Video", "audio": "Audio"}
STATUS = {
    "quoted": "ожидает подтверждения",
    "queued": "в очереди",
    "working": "подготовка",
    "submitted": "генерация",
    "done": "готово",
    "failed": "не удалось",
    "unknown": "статус требует проверки",
    "delivery_failed": "результат готов, доставка не подтверждена",
    "cancelled": "устаревший расчёт",
}


def allowed(telegram_id):
    settings = get_settings()
    allowed_ids = {value.strip() for value in settings.telegram_director_allowed_ids.split(",") if value.strip()}
    return is_admin(telegram_id) or settings.telegram_director_public_enabled or telegram_id in allowed_ids


def trim_enabled():
    return get_settings().telegram_director_trim_enabled


def reference_key(ref):
    seconds = ref.get("tail_seconds")
    if seconds is None:
        return ref["id"]
    if ref["kind"] != "video" or type(seconds) is not int or not 2 <= seconds <= 45:
        raise ValueError("invalid_trim")
    return f"{ref['id']}:tail:{seconds}"


def reference_name(ref):
    suffix = f" · последние {ref['tail_seconds']} с" if ref.get("tail_seconds") is not None else ""
    return ref["name"] + suffix


def owned(model, partner_id, telegram_id):
    return select(model).where(model.partner_id == partner_id, model.telegram_id == telegram_id)


async def asset_for(db, partner_id, telegram_id, asset_id):
    return await db.scalar(owned(DirectorAsset, partner_id, telegram_id).where(DirectorAsset.id == asset_id))


async def scene_for(db, partner_id, telegram_id, scene_id):
    return await db.scalar(owned(DirectorScene, partner_id, telegram_id).where(DirectorScene.id == scene_id))


def numbered(refs):
    counts = Counter()
    for ref in refs:
        counts[ref["kind"]] += 1
        yield f"{LABEL[ref['kind']]} {counts[ref['kind']]}", ref


def request_prompt(kind, prompt, refs):
    """Freeze a provider-visible legend without changing the editable prompt."""
    if kind != "video" or not refs or not prompt.strip():
        return prompt
    # Match the provider arrays: independent ordinals, grouped in wire order.
    labels = list(numbered(refs))
    lines = [
        f"@{label} — {' '.join(ref['name'].split()).replace('@', '＠')}"
        for ref_kind in LABEL
        for label, ref in labels
        if ref["kind"] == ref_kind
    ]
    prefix = "\n".join(lines)
    return prompt if prompt.startswith(prefix + "\n\n") else prefix + "\n\n" + prompt


def build_body(kind, prompt, settings, refs, urls):
    fields = {"prompt": prompt, "resolution": settings["resolution"], "aspect_ratio": settings["aspect_ratio"]}
    if kind == "image":
        protocol = "images/edits" if refs else "images/generations"
        body = {"model": "nano-banana-2.1", "n": 1, **fields}
        if refs:
            if any(r["kind"] != "image" for r in refs):
                raise ValueError("image_requires_image_references")
            body["images"] = [{"image_url": urls[reference_key(r)]} for r in refs]
    else:
        protocol = "videos/generations"
        body = {"model": "happywan", "duration": settings["duration"], "generate_audio": True, **fields}
        for ref_kind in LABEL:
            items = [{"url": urls[reference_key(r)]} for r in refs if r["kind"] == ref_kind]
            if items:
                body[f"reference_{ref_kind}s"] = items
    return protocol, validate_request(protocol, body)


def default_settings(kind):
    return {
        "resolution": "2K" if kind == "image" else "720p",
        "aspect_ratio": "16:9",
        **({"duration": 8} if kind == "video" else {}),
    }


def add_reference(scene, asset):
    if scene.kind == "image":
        if asset.kind != "image" or len(scene.refs) >= image_reference_limit("nano-banana-2.1"):
            raise ValueError("reference_limit")
    else:
        limits = dict(zip(LABEL, video_reference_limits("happywan")[:3], strict=True))
        if (
            len(scene.refs) >= video_reference_limits("happywan")[3]
            or sum(r["kind"] == asset.kind for r in scene.refs) >= limits[asset.kind]
        ):
            raise ValueError("reference_limit")
    scene.refs = [*scene.refs, {"id": asset.id, "kind": asset.kind, "name": asset.name}]
    scene.revision += 1


async def context(event, db):
    user = str(event.from_user.id)
    partner = await partner_for(db, user) if allowed(user) else None
    if partner is None:
        await show(event, "Режиссёрский раздел пока недоступен.")
        return None, user
    return partner, user


def state(dialog, name="home", **data):
    dialog.state, dialog.data = "director_" + name, data


async def scene_screen(event, db, dialog, scene):
    state(dialog, "scene", scene_id=scene.id)
    refs = "\n".join(f"{label} — {reference_name(r)}" for label, r in numbered(scene.refs)) or "Пока нет референсов"
    settings = scene.settings
    model = "HappyWan" if scene.kind == "video" else "Nano Banana 2.1"
    config = f"{settings['resolution']} · {settings['aspect_ratio']}"
    if scene.kind == "video":
        config += f" · {settings['duration']} с"
    # Telegram text is bounded; do not truncate the persisted prompt or request.
    preview = scene.prompt[:350] + ("…" if len(scene.prompt) > 350 else "") if scene.prompt else "Не задан"
    buttons = [
        ("📚 Выбрать из библиотеки", f"d:pick:{scene.id}:0"),
        ("📎 Загрузить новый референс", f"d:upload:{scene.id}"),
        ("✏️ Промпт", f"d:prompt:{scene.id}"),
        ("⚙️ Настройки", f"d:settings:{scene.id}"),
    ]
    if trim_enabled() and any(r["kind"] == "video" for r in scene.refs):
        buttons.append(("✂️ Обрезать видеореференс", f"d:trims:{scene.id}"))
    if scene.refs:
        buttons.append(("🔄 Заменить референс", f"d:replace:{scene.id}"))
        buttons.append(("➖ Убрать референс", f"d:remove:{scene.id}"))
    if scene.kind == "video" and any(r["kind"] == "audio" for r in scene.refs):
        buttons.append(("🔇 Очистить аудиорефы", f"d:clearaudio:{scene.id}:{scene.revision}"))
    buttons.extend(
        [
            ("💰 Проверить цену", f"d:quote:{scene.id}"),
            ("🗂 Запуски сцены", f"d:runs:{scene.id}"),
            ("📋 Копировать сцену", f"d:copy:{scene.id}"),
        ]
    )
    await show(
        event,
        f"🎬 {scene.name}\n{model} · {config}\n\n{refs[:1500]}\n\nПромпт: {preview}",
        keyboard(*buttons, back="d:home"),
    )


async def home(event, db, dialog, partner, user):
    state(dialog)
    await show(
        event,
        "🎬 Режиссёр\n\nЛичная библиотека материалов и черновики сцен.",
        keyboard(
            ("🎞 Новая видеосцена", "d:new:video"),
            ("🖼 Создать фотореференс", "d:new:image"),
            ("📚 Моя библиотека", "d:lib:0"),
            ("🗂 Мои сцены", "d:scenes:0"),
            back="main_menu",
        ),
    )


def page_of(value):
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 5 else 0


async def paged(event, db, dialog, partner, user, *, scene=None, pages=0, scenes=False, replace_index=None):
    model = DirectorScene if scenes else DirectorAsset
    query = owned(model, partner.id, user)
    if replace_index is not None:
        query = query.where(DirectorAsset.kind == scene.refs[replace_index]["kind"])
    elif scene and scene.kind == "image":
        query = query.where(DirectorAsset.kind == "image")
    rows = (
        await db.scalars(query.order_by(model.created_at.desc(), model.id.desc()).offset(pages * PAGE).limit(PAGE + 1))
    ).all()
    buttons = []
    for row in rows[:PAGE]:
        if scenes:
            buttons.append((row.name, f"d:scene:{row.id}"))
        elif replace_index is not None:
            buttons.append(
                (f"{LABEL[row.kind]} · {row.name}", f"d:swap:{scene.id}:{scene.revision}:{replace_index}:{row.id}")
            )
        elif scene:
            buttons.append((f"{LABEL[row.kind]} · {row.name}", f"d:add:{scene.id}:{row.id}"))
        else:
            buttons.append((f"{LABEL[row.kind]} · {row.name}", f"d:asset:{row.id}"))
    prefix = f"d:pick:{scene.id}:" if scene else "d:scenes:" if scenes else "d:lib:"
    if replace_index is not None:
        prefix = f"d:replacepick:{scene.id}:{scene.revision}:{replace_index}:"
    if pages:
        buttons.append(("◀️ Предыдущая", prefix + str(pages - 1)))
    if len(rows) > PAGE:
        buttons.append(("Следующая ▶️", prefix + str(pages + 1)))
    if not scene and not scenes:
        buttons.append(("📎 Добавить материал", "d:upload:lib"))
    state(dialog)
    await show(
        event,
        "Выберите материал. Номер назначается в этой сцене."
        if scene
        else "Мои сцены"
        if scenes
        else "📚 Моя библиотека",
        keyboard(*buttons, back=f"d:scene:{scene.id}" if scene else "d:home"),
    )


async def settings_screen(event, scene):
    kind = scene.kind
    buttons = [
        (f"{'✓ ' if scene.settings['resolution'] == r else ''}{r}", f"d:set:{scene.id}:resolution:{r}")
        for r in (("1K", "2K", "4K") if kind == "image" else ("480p", "720p", "1080p"))
    ]
    for ratio in sorted(nano_aspect_ratios("nano-banana-2.1") if kind == "image" else video_aspect_ratios("happywan")):
        buttons.append(
            (
                f"{'✓ ' if scene.settings['aspect_ratio'] == ratio else ''}{ratio}",
                f"d:set:{scene.id}:ratio:{ratio.replace(':', 'x')}",
            )
        )
    if kind == "video":
        buttons.append((f"✏️ Длительность · {scene.settings['duration']} с", f"d:duration:{scene.id}"))
        for sec in (5, 8, 10, 15, 20, 30, 45):
            buttons.append((f"{sec} с", f"d:set:{scene.id}:duration:{sec}"))
    await show(event, "Настройки сцены", keyboard(*buttons, back=f"d:scene:{scene.id}"))


async def quote_scene(event, db, dialog, partner, user, scene):
    # A webhook-configured key would forward private creative results to a third party.
    key = await db.scalar(
        select(ApiKey)
        .where(ApiKey.partner_id == partner.id, ApiKey.is_active.is_(True), ApiKey.webhook_url.is_(None))
        .order_by(ApiKey.created_at, ApiKey.id)
        .limit(1)
    )
    if key is None:
        await show(
            event,
            "Нужен собственный активный API-ключ без webhook.",
            keyboard(("🔑 API-ключи", "api_keys:0"), back=f"d:scene:{scene.id}"),
        )
        return
    try:
        for ref in scene.refs:
            asset = await asset_for(db, partner.id, user, ref["id"])
            if asset is None or asset.kind != ref["kind"]:
                raise ValueError("missing_reference")
        if any(r.get("tail_seconds") is not None for r in scene.refs) and not trim_enabled():
            raise ValueError("trim_unavailable")
        urls = {reference_key(r): f"https://example.invalid/{reference_key(r)}" for r in scene.refs}
        wire_prompt = request_prompt(scene.kind, scene.prompt, scene.refs)
        if scene.kind == "video" and len(wire_prompt) > 20000:
            await show(
                event,
                "Промпт вместе с метками референсов превышает 20 000 символов. Сократите текст.",
                keyboard(back=f"d:scene:{scene.id}"),
            )
            return
        protocol, body = build_body(scene.kind, wire_prompt, scene.settings, scene.refs, urls)
        amount = Decimal(await _estimate(db, partner, SimpleNamespace(protocol=protocol, body=body)))
    except (ValueError, HTTPException):
        await show(
            event,
            "Не получается рассчитать цену. Проверьте промпт, референсы и настройки.",
            keyboard(back=f"d:scene:{scene.id}"),
        )
        return
    run = DirectorRun(
        partner_id=partner.id,
        telegram_id=user,
        scene_id=scene.id,
        api_key_id=key.id,
        estimate_rub=amount,
        expires_at=utc_now() + timedelta(minutes=5),
        snapshot={
            "name": scene.name,
            "kind": scene.kind,
            "prompt": scene.prompt,
            "request_prompt": wire_prompt,
            "audio_pad": bool(scene.kind == "video" and get_settings().telegram_director_audio_pad_enabled),
            "settings": dict(scene.settings),
            "refs": list(scene.refs),
            "revision": scene.revision,
        },
    )
    db.add(run)
    await db.flush()
    state(dialog)
    audio_notice = ("Короткие аудиорефы автоматически дополняются тишиной до 2,4 с.\n"
                    if run.snapshot["audio_pad"] and any(r["kind"] == "audio" for r in scene.refs) else "")
    await show(
        event,
        f"Предварительная стоимость / верхняя оценка: {amount:.2f} ₽.\n"
        f"{audio_notice}"
        "Оплата по фактическому использованию.\nЗапустить эту версию сцены?",
        keyboard(("🎬 Создать", f"d:confirm:{run.id}"), back=f"d:scene:{scene.id}"),
    )


async def handle_callback(event, db, dialog, data):
    partner, user = await context(event, db)
    if partner is None:
        return
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    arg = parts[2] if len(parts) > 2 else ""
    if action == "home":
        return await home(event, db, dialog, partner, user)
    if action == "new" and arg in {"video", "image"}:
        state(dialog, "name_scene", kind=arg)
        return await show(event, "Как назовём сцену или фотореференс?", keyboard(back="d:home"))
    if action in {"lib", "scenes"}:
        return await paged(event, db, dialog, partner, user, pages=page_of(arg), scenes=action == "scenes")
    if action in {"asset", "delasset", "deleteasset"}:
        asset = await asset_for(db, partner.id, user, arg)
        if not asset:
            return await show(event, "Материал не найден.", keyboard(back="d:lib:0"))
        if action == "deleteasset":
            await db.delete(asset)
            return await paged(event, db, dialog, partner, user)
        if action == "delasset":
            return await show(
                event,
                "Удалить материал из вашей библиотеки? Старые сцены с ним потребуют замены.",
                keyboard(("Удалить", f"d:deleteasset:{asset.id}"), back=f"d:asset:{asset.id}"),
            )
        state(dialog)
        send = {
            "photo": event.bot.send_photo,
            "video": event.bot.send_video,
            "audio": event.bot.send_audio,
            "document": event.bot.send_document,
        }[asset.telegram_media]
        await send(int(user), asset.file_id, caption=asset.name, protect_content=True)
        return await show(
            event,
            f"{LABEL[asset.kind]} · {asset.name}",
            keyboard(("🗑 Удалить", f"d:delasset:{asset.id}"), back="d:lib:0"),
        )
    if action in {"confirm", "retrydelivery"}:
        run = await db.scalar(owned(DirectorRun, partner.id, user).where(DirectorRun.id == arg).with_for_update())
        if not run:
            return await show(event, "Запуск не найден.", keyboard(back="d:home"))
        scene = await scene_for(db, partner.id, user, run.scene_id)
        if action == "retrydelivery":
            if run.status == "delivery_failed" and run.generation_id:
                run.status = "submitted"
                await db.commit()
                return await show(
                    event, "Повторяем только доставку, без новой генерации.", keyboard(back=f"d:runs:{run.scene_id}")
                )
            return await show(event, "Повтор доставки сейчас не требуется.", keyboard(back=f"d:runs:{run.scene_id}"))
        if run.status != "quoted":
            return await show(
                event, f"Запуск: {STATUS.get(run.status, run.status)}.", keyboard(back=f"d:scene:{run.scene_id}")
            )
        expires = run.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=utc_now().tzinfo)
        if not scene or expires <= utc_now() or scene.revision != run.snapshot["revision"]:
            return await show(
                event, "Расчёт устарел. Проверьте актуальную цену.", keyboard(back=f"d:scene:{run.scene_id}")
            )
        active = await db.scalar(
            owned(DirectorRun, partner.id, user)
            .where(DirectorRun.scene_id == run.scene_id, DirectorRun.status.in_(("queued", "working", "submitted")))
            .limit(1)
        )
        if active is not None:
            return await show(event, "У этой сцены уже есть активный запуск.", keyboard(back=f"d:runs:{run.scene_id}"))
        await db.execute(
            update(DirectorRun)
            .where(
                DirectorRun.partner_id == partner.id,
                DirectorRun.telegram_id == user,
                DirectorRun.scene_id == run.scene_id,
                DirectorRun.status == "quoted",
                DirectorRun.id != run.id,
            )
            .values(status="cancelled")
        )
        run.status = "queued"
        await db.commit()  # Acknowledge only a durable, one-shot queue entry.
        return await show(
            event,
            "✅ Задача в очереди. Результат придёт сюда.",
            keyboard(("Запуски", f"d:runs:{run.scene_id}"), back="d:home"),
        )
    if action == "upload" and arg == "lib":
        state(dialog, "upload", scene_id=None)
        return await show(event, "Пришлите фото, видео или аудиофайл (MP3/WAV).", keyboard(back="d:lib:0"))
    scene = await scene_for(db, partner.id, user, arg)
    if scene is None:
        return await show(event, "Сцена не найдена.", keyboard(back="d:home"))
    if action == "scene":
        return await scene_screen(event, db, dialog, scene)
    if action == "copy":
        copied = DirectorScene(
            partner_id=partner.id,
            telegram_id=user,
            name=scene.name[:92] + " (копия)",
            kind=scene.kind,
            prompt=scene.prompt,
            refs=list(scene.refs),
            settings=dict(scene.settings),
        )
        db.add(copied)
        await db.flush()
        return await scene_screen(event, db, dialog, copied)
    if action == "trims" and trim_enabled():
        state(dialog, "scene", scene_id=scene.id)
        return await show(
            event,
            "Выберите видеореференс. Оригинал в библиотеке не изменится.",
            keyboard(*[
                (f"{label} — {reference_name(ref)}", f"d:trim:{scene.id}:{scene.revision}:{idx}")
                for idx, (label, ref) in enumerate(numbered(scene.refs)) if ref["kind"] == "video"
            ], back=f"d:scene:{scene.id}"),
        )
    if action in {"trim", "trimclear"} and trim_enabled() and len(parts) == 5:
        if not parts[3].isascii() or not parts[3].isdigit() or not parts[4].isascii() or not parts[4].isdigit():
            return await scene_screen(event, db, dialog, scene)
        revision, index = int(parts[3]), int(parts[4])
        if revision != scene.revision or index >= len(scene.refs) or scene.refs[index]["kind"] != "video":
            return await scene_screen(event, db, dialog, scene)
        if action == "trimclear":
            scene.refs = [{k: v for k, v in ref.items() if k != "tail_seconds"} if i == index else ref
                          for i, ref in enumerate(scene.refs)]
            scene.revision += 1
            return await scene_screen(event, db, dialog, scene)
        state(dialog, "trim", scene_id=scene.id, revision=revision, index=index)
        return await show(event, "Сколько последних секунд взять? Введите 2–45 (например, 14). "
                          "Оригинал сохраняется; длительность новой сцены не меняется.",
                          keyboard(("Использовать целиком", f"d:trimclear:{scene.id}:{revision}:{index}"),
                                   back=f"d:scene:{scene.id}"))
    if action == "replace":
        return await show(
            event,
            "Выберите слот. Его номер сохранится.",
            keyboard(
                *[
                    (f"{label} — {ref['name']}", f"d:replacepick:{scene.id}:{scene.revision}:{idx}:0")
                    for idx, (label, ref) in enumerate(numbered(scene.refs))
                ],
                back=f"d:scene:{scene.id}",
            ),
        )
    if action in {"replacepick", "swap"} and len(parts) == 6 and parts[3].isdigit() and parts[4].isdigit():
        revision, index = int(parts[3]), int(parts[4])
        if revision != scene.revision or index >= len(scene.refs):
            return await scene_screen(event, db, dialog, scene)
        if action == "replacepick":
            return await paged(
                event, db, dialog, partner, user, scene=scene, pages=page_of(parts[5]), replace_index=index
            )
        asset = await asset_for(db, partner.id, user, parts[5])
        if asset is None or asset.kind != scene.refs[index]["kind"]:
            return await scene_screen(event, db, dialog, scene)
        scene.refs = [
            {"id": asset.id, "kind": asset.kind, "name": asset.name} if i == index else ref
            for i, ref in enumerate(scene.refs)
        ]
        scene.revision += 1
        return await scene_screen(event, db, dialog, scene)
    if action == "pick":
        return await paged(event, db, dialog, partner, user, scene=scene, pages=page_of(parts[3]))
    if action == "add" and len(parts) == 4:
        asset = await asset_for(db, partner.id, user, parts[3])
        if asset is None:
            return await show(event, "Материал не найден.", keyboard(back=f"d:scene:{scene.id}"))
        try:
            add_reference(scene, asset)
        except ValueError:
            return await show(
                event,
                "Этот вид или количество референсов не поддерживается моделью.",
                keyboard(back=f"d:scene:{scene.id}"),
            )
        return await scene_screen(event, db, dialog, scene)
    if action == "upload":
        state(dialog, "upload", scene_id=scene.id)
        return await show(event, "Пришлите фото, видео или аудиофайл (MP3/WAV).", keyboard(back=f"d:scene:{scene.id}"))
    if action == "prompt":
        state(dialog, "prompt", scene_id=scene.id, new=True)
        return await show(
            event,
            "Отправляйте промпт одним или несколькими сообщениями. Затем нажмите «Готово».",
            keyboard(("Готово", f"d:scene:{scene.id}"), back=f"d:scene:{scene.id}"),
        )
    if action == "settings":
        return await settings_screen(event, scene)
    if action == "duration" and scene.kind == "video":
        state(dialog, "duration", scene_id=scene.id)
        return await show(event, "Введите длительность от 2 до 45 секунд.", keyboard(back=f"d:scene:{scene.id}"))
    if action == "set" and len(parts) == 5:
        field, value = parts[3:]
        choices = {
            "resolution": {"1K", "2K", "4K"} if scene.kind == "image" else {"480p", "720p", "1080p"},
            "ratio": nano_aspect_ratios("nano-banana-2.1")
            if scene.kind == "image"
            else video_aspect_ratios("happywan"),
        }
        if field == "duration" and scene.kind == "video" and value.isdigit() and 2 <= int(value) <= 45:
            scene.settings = {**scene.settings, "duration": int(value)}
        elif field in choices and value.replace("x", ":") in choices[field]:
            scene.settings = {
                **scene.settings,
                ("aspect_ratio" if field == "ratio" else field): value.replace("x", ":"),
            }
        else:
            return await settings_screen(event, scene)
        scene.revision += 1
        return await settings_screen(event, scene)
    if action == "clearaudio" and len(parts) == 4 and parts[3].isdigit() and scene.kind == "video":
        if int(parts[3]) == scene.revision and any(r["kind"] == "audio" for r in scene.refs):
            scene.refs = [ref for ref in scene.refs if ref["kind"] != "audio"]
            scene.revision += 1
        return await scene_screen(event, db, dialog, scene)
    if action == "remove":
        return await show(
            event,
            "Какой референс убрать? Остальные будут перенумерованы.",
            keyboard(
                *[
                    (f"{label} — {ref['name']}", f"d:drop:{scene.id}:{scene.revision}:{i}")
                    for i, (label, ref) in enumerate(numbered(scene.refs))
                ],
                back=f"d:scene:{scene.id}",
            ),
        )
    if action == "drop" and len(parts) == 5 and parts[3].isdigit() and parts[4].isdigit():
        if int(parts[3]) != scene.revision:
            return await scene_screen(event, db, dialog, scene)
        i = int(parts[4])
        if i < len(scene.refs):
            scene.refs = [r for j, r in enumerate(scene.refs) if i != j]
            scene.revision += 1
        return await scene_screen(event, db, dialog, scene)
    if action == "quote":
        return await quote_scene(event, db, dialog, partner, user, scene)
    if action == "runs":
        runs = (
            await db.scalars(
                owned(DirectorRun, partner.id, user)
                .where(DirectorRun.scene_id == scene.id, DirectorRun.status != "quoted")
                .order_by(DirectorRun.created_at.desc())
                .limit(8)
            )
        ).all()
        return await show(
            event,
            "🗂 Запуски\n"
            + (
                "\n".join(f"{r.created_at:%d.%m %H:%M} · {STATUS.get(r.status, r.status)}" for r in runs)
                or "Ещё нет запусков"
            ),
            keyboard(
                *[
                    (f"Доставить повторно · {r.created_at:%d.%m %H:%M}", f"d:retrydelivery:{r.id}")
                    for r in runs
                    if r.status == "delivery_failed" and r.generation_id
                ],
                back=f"d:scene:{scene.id}",
            ),
        )
    return await scene_screen(event, db, dialog, scene)


def telegram_file(event):
    if event.photo:
        media = event.photo[-1]
        return "image", media.file_id, media.file_size, "photo"
    for kind in ("video", "audio"):
        media = getattr(event, kind, None)
        if media:
            return kind, media.file_id, media.file_size, kind
    if event.document:
        mime = event.document.mime_type or ""
        kind = mime.split("/", 1)[0]
        if kind not in LABEL:
            suffix = (event.document.file_name or "").lower().rsplit(".", 1)[-1]
            kind = {
                "png": "image",
                "jpg": "image",
                "jpeg": "image",
                "webp": "image",
                "mp4": "video",
                "mov": "video",
                "wav": "audio",
                "mp3": "audio",
            }.get(suffix, "")
        if kind in LABEL:
            return kind, event.document.file_id, event.document.file_size, "document"
    return None


async def handle_message(event, db, dialog, value):
    partner, user = await context(event, db)
    if not partner:
        return
    name = dialog.state.removeprefix("director_")
    sid = dialog.data.get("scene_id")
    scene = await scene_for(db, partner.id, user, sid) if sid else None
    if name == "name_scene" and 1 <= len(value) <= 100:
        kind = dialog.data["kind"]
        scene = DirectorScene(
            partner_id=partner.id, telegram_id=user, name=value, kind=kind, settings=default_settings(kind), refs=[]
        )
        db.add(scene)
        await db.flush()
        return await scene_screen(event, db, dialog, scene)
    if name in {"upload", "name_asset", "scene", "home"} and telegram_file(event):
        file = telegram_file(event)
        if file[2] is not None and file[2] > MAX_FILE:
            return await show(
                event,
                "Файл больше 20 МБ — предел скачивания Telegram.",
                keyboard(back=f"d:scene:{sid}" if sid else "d:lib:0"),
            )
        pending = list(dialog.data.get("pending", [])) if name == "name_asset" else []
        # Bound only the pending naming queue, not the durable library.
        if len(pending) >= 70:
            return await show(
                event,
                "Сначала назовите уже полученные материалы.",
                keyboard(back=f"d:scene:{sid}" if sid else "d:lib:0"),
            )
        pending.append({"kind": file[0], "file_id": file[1], "byte_size": file[2], "telegram_media": file[3]})
        state(dialog, "name_asset", scene_id=sid, pending=pending)
        return await show(
            event,
            f"Материалов ожидают названия: {len(pending)}. Назовите первый ({LABEL[pending[0]['kind']]}).",
            keyboard(back=f"d:scene:{sid}" if sid else "d:lib:0"),
        )
    if name == "upload":
        return await show(
            event, "Пришлите фото, видео либо аудио MP3/WAV.", keyboard(back=f"d:scene:{sid}" if sid else "d:lib:0")
        )
    if name == "name_asset" and 1 <= len(value) <= 100:
        pending = list(dialog.data.get("pending", []))
        if not pending:
            return await home(event, db, dialog, partner, user)
        asset = DirectorAsset(partner_id=partner.id, telegram_id=user, name=value, **pending.pop(0))
        db.add(asset)
        await db.flush()
        added = True
        if scene:
            try:
                add_reference(scene, asset)
            except ValueError:
                added = False
        if pending:
            state(dialog, "name_asset", scene_id=sid, pending=pending)
            return await show(
                event,
                f"Сохранено. Назовите следующий материал ({LABEL[pending[0]['kind']]}). Осталось: {len(pending)}.",
                keyboard(back=f"d:scene:{sid}" if sid else "d:lib:0"),
            )
        if scene and not added:
            return await show(
                event,
                "Материал в библиотеке, но тип или количество не поддерживается моделью.",
                keyboard(back=f"d:scene:{scene.id}"),
            )
        if scene:
            return await scene_screen(event, db, dialog, scene)
        return await paged(event, db, dialog, partner, user)
    if scene and name == "prompt" and value:
        prompt = value if dialog.data.get("new") else scene.prompt + "\n" + value
        if len(prompt) > 20000:
            return await show(
                event,
                "Промпт превышает 20 000 символов. Отправьте более короткую часть.",
                keyboard(back=f"d:scene:{scene.id}"),
            )
        scene.prompt = prompt
        scene.revision += 1
        state(dialog, "prompt", scene_id=scene.id, new=False)
        return await show(
            event,
            f"Промпт сохранён: {len(prompt)} символов. Можно дописать.",
            keyboard(("Готово", f"d:scene:{scene.id}"), back=f"d:scene:{scene.id}"),
        )
    if scene and name == "trim":
        index, revision = dialog.data.get("index"), dialog.data.get("revision")
        if (not trim_enabled() or type(index) is not int or not 0 <= index < len(scene.refs)
                or revision != scene.revision or scene.refs[index]["kind"] != "video"):
            return await scene_screen(event, db, dialog, scene)
        if not value.isascii() or not value.isdigit() or len(value) > 2 or not 2 <= int(value) <= 45:
            return await show(event, "Введите целое число от 2 до 45.", keyboard(back=f"d:scene:{scene.id}"))
        scene.refs = [{**ref, "tail_seconds": int(value)} if i == index else ref for i, ref in enumerate(scene.refs)]
        scene.revision += 1
        return await scene_screen(event, db, dialog, scene)
    if scene and name == "duration" and value.isascii() and value.isdigit() and 2 <= int(value) <= 45:
        scene.settings = {**scene.settings, "duration": int(value)}
        scene.revision += 1
        return await scene_screen(event, db, dialog, scene)
    await show(
        event, "Выберите действие или завершите текущий ввод.", keyboard(back=f"d:scene:{sid}" if sid else "d:home")
    )
