"""Reviewed public video examples, without private procurement metadata."""

import json
from html import escape

REVIEWED_VIDEO_MODELS = {"kling-4.5-preview", "kling-4.0", "minimax-h3", "wan-3", "wan-3-prime",
                         "happywan", "seedance-2.6-flash"}
EXAMPLES = {
    "seedance-2.6-flash": [
        {"model": "seedance-2.6-flash", "prompt": "Move smoothly between the frames", "duration": 5,
         "resolution": "720p", "aspect_ratio": "adaptive",
         "start_image": {"url": "https://media.example.com/first.png"},
         "end_image": {"url": "https://media.example.com/last.png"}},
        {"model": "seedance-2.6-flash", "prompt": "Follow the motion in @Video 1", "duration": 5,
         "resolution": "1080p", "generate_audio": False,
         "reference_videos": [{"url": "https://media.example.com/reference.mp4"}]},
    ],
    "kling-4.5-preview": [
        {"model": "kling-4.5-preview", "prompt": "Track a blue ball across a table", "duration": 4,
         "draft": True},
        {"model": "kling-4.5-preview", "draft_task": {"id": "11111111-1111-4111-8111-111111111111"}},
        {"model": "kling-4.5-preview", "prompt": "Move between the two frames", "duration": 5,
         "start_image": {"url": "https://media.example.com/first.png"},
         "end_image": {"url": "https://media.example.com/last.png"}, "generate_audio": False},
    ],
    "kling-4.0": [
        {"model": "kling-4.0", "prompt": "A slow aerial shot over a foggy pine forest at sunrise",
         "duration": 5, "resolution": "720p", "aspect_ratio": "16:9", "generate_audio": True},
        {"model": "kling-4.0", "prompt": "Let @Image 1 follow the motion from @Video 1",
         "duration": 5, "resolution": "1080p", "aspect_ratio": "adaptive", "generate_audio": False,
         "reference_images": [{"url": "https://media.example.com/subject.png"}],
         "reference_videos": [{"url": "https://media.example.com/motion.mp4"}]},
    ],
    "minimax-h3": [
        {"model": "minimax-h3", "prompt": "A slow camera move around a ceramic cup", "duration": 5,
         "resolution": "768p", "aspect_ratio": "16:9"},
        {"model": "minimax-h3", "prompt": "Follow the movement in @Video 1", "duration": 5,
         "resolution": "2k", "reference_videos": [{"url": "https://media.example.com/reference.mp4"}]},
        {"model": "minimax-h3", "prompt": "Move smoothly between the frames", "duration": 5,
         "start_image": {"url": "https://media.example.com/first.png"},
         "end_image": {"url": "https://media.example.com/last.png"}, "aspect_ratio": "adaptive"},
    ],
    "happywan": [
        {"model": "happywan", "prompt": "A slow camera move around a ceramic cup", "duration": 5,
         "resolution": "720p", "aspect_ratio": "9:16", "generate_audio": False},
        {"model": "happywan", "prompt": "Follow the movement in @Video 1", "duration": 5,
         "resolution": "720p", "reference_videos": [{"url": "https://media.example.com/reference.mp4"}]},
        {"model": "happywan", "prompt": "Make the colors warmer", "omni_reference_task_type": "edit",
         "resolution": "720p", "reference_videos": [{"url": "https://media.example.com/source.mp4"}]},
    ],
    "wan-3": [
        {"model": "wan-3", "prompt": "A slow camera move around a ceramic cup", "duration": 5,
         "resolution": "720p", "generate_audio": False, "seed": 42},
        {"model": "wan-3", "prompt": "Make the colors in @Video 1 warmer",
         "omni_reference_task_type": "edit", "resolution": "720p",
         "reference_videos": [{"url": "https://media.example.com/source.mp4"}]},
    ],
    "wan-3-prime": [
        {"model": "wan-3-prime", "prompt": "Animate the subject in @Image 1", "duration": 5,
         "resolution": "720p", "aspect_ratio": "16:9",
         "reference_images": [{"url": "https://media.example.com/reference.jpg"}]},
    ],
}

LIMITS = {
    "seedance-2.6-flash": (
        "4–30 секунд; 720p, 1080p; до 10 фото, 5 видео и 5 аудио. Описание обязательно. "
        "Для первого и последнего кадров используйте adaptive; не смешивайте кадры и референсы. "
        "Аудио требует фото или видео. Видео и аудио: 2–30 секунд на файл, суммарно до 30 секунд на тип. "
        "С входным видео применяется тариф video_input и подтверждённое usage.billed_seconds_exact.",
        "4–30 seconds; 720p, 1080p; up to 10 images, 5 videos and 5 audio clips. A prompt is required. "
        "Use adaptive for boundary frames; do not combine frames and references. "
        "Audio requires a visual reference. Videos and audio: 2–30 seconds per file, 30 seconds total per type. "
        "Video input uses the video_input rate and confirmed usage.billed_seconds_exact.",
    ),
    "kling-4.5-preview": (
        "4–45 секунд; 1080p для готового видео, 480p только с draft: true. "
        "Поддерживаются текст, первый кадр или первый и последний кадры по HTTPS. "
        "Соотношения сторон: 21:9, 16:9, 4:3, 1:1, 3:4, 9:16. По умолчанию 5 секунд и 16:9. "
        "Описание обязательно, до 40 000 байт UTF-8. Входные видео, аудио и отдельные референсы не принимаются. "
        "Черновик и готовое видео оплачиваются по подтверждённым секундам каждого результата.",
        "4–45 seconds; 1080p final, 480p with draft: true only. Use text, a first frame, or both boundary frames "
        "via HTTPS. Ratios: 21:9, 16:9, 4:3, 1:1, 3:4, 9:16. Defaults: 5 seconds and 16:9. Prompt required, up to "
        "40,000 UTF-8 bytes. Input videos, audio and separate reference lists are not supported. "
        "Draft and final videos are billed on the verified seconds of each result.",
    ),
    "kling-4.0": (
        "3–30 сек; 720p / 1080p; до 10 изображений и 5 видео, всего 15; reference_audios не "
        "поддерживается. Текстовое описание (prompt) обязательно: до 26 000 английских или 11 000 других символов. "
        "Соотношения сторон: 21:9, 16:9, 1:1, 9:16; с референсами также adaptive. Входные видеоролики: "
        "3–30 сек каждый, до 30 сек суммарно. Кадры, seed и watermark не поддерживаются. "
        "generate_audio по умолчанию true; false создаёт видео без звука. При наличии входного видео "
        "применяется отдельный "
        "тариф video_input. Итоговое списание рассчитывается по подтверждённому значению usage.billed_seconds.",
        "3–30 seconds; 720p / 1080p; up to 10 images and 5 videos, 15 total; reference_audios is "
        "unsupported. A prompt is required: up to 26,000 English or 11,000 other characters. Ratios: "
        "21:9, 16:9, 1:1, 9:16; reference requests also support adaptive. Reference videos: 3–30 "
        "seconds each, 30 seconds total. Frames, seed and watermark are unsupported. generate_audio "
        "defaults to true; false creates a silent result. A video reference selects the separate video_input "
        "rate; confirmed usage.billed_seconds determines the final charge.",
    ),
    "minimax-h3": (
        "4–15 сек; 768p / 2k; до 9 изображений, 3 видео, 3 аудио, всего 12. "
        "Текстовое описание (prompt) обязательно, до 7000 символов. Входные видео и аудио: 2–15 сек, суммарно "
        "до 15 сек на тип. "
        "Для передачи аудиореференса необходимо также передать изображение или видео. Первый и последний кадры "
        "нельзя смешивать с референсами; "
        "aspect_ratio для кадров: adaptive или не указан. Seed и отключение звука не поддерживаются.",
        "4–15 seconds; 768p / 2k; up to 9 images, 3 videos, 3 audios, 12 total. "
        "Required prompt: at most 7000 characters. Video/audio references: 2–15 seconds, 15 total per type. "
        "Audio needs an image or video. Frames cannot mix with references; frame aspect_ratio is adaptive "
        "or omitted. No seed or silent output.",
    ),
    "happywan": (
        "2–45 сек; 480p / 720p / 1080p; до 50 изображений, 10 видео и 10 аудио. "
        "Секунды видеореференсов складываются с секундами результата и оплачиваются по тому же тарифу. "
        "Фото и аудио не добавляют секунды. Для edit не передавайте duration и aspect_ratio. Seed не поддерживается.",
        "2–45 seconds; 480p / 720p / 1080p; up to 50 images, 10 videos and 10 audios. "
        "Reference video seconds are added to output seconds at the same rate. "
        "Photos and audio do not add seconds. Omit duration and aspect_ratio for edits. Seed is unsupported.",
    ),
    "wan-3": (
        "2–30 сек; 480p / 720p / 1080p; до 10 изображений, 5 видео, 5 аудио, всего 20. "
        "Текстовое описание (prompt) обязательно, до 20000 символов. Поддерживаются первый и последний кадры, а "
        "также режим edit. "
        "В режиме edit не передавайте duration, aspect_ratio и size: размеры определяются по первому входному видео. "
        "Поддерживаются seed от 0 до 4294967295 и generate_audio: false.",
        "2–30 seconds; 480p / 720p / 1080p; up to 10 images, 5 videos, 5 audios, 20 total. "
        "Required prompt: at most 20000 characters. Frames and edit are supported. In edit omit duration, "
        "aspect_ratio and size: the first video determines dimensions. Seed 0–4294967295 and "
        "generate_audio: false are supported.",
    ),
    "wan-3-prime": (
        "4–30 сек; 480p / 720p / 1080p; до 10 изображений, 5 видео, 5 аудио, всего 20. "
        "Текстовое описание (prompt) обязательно, до 20000 символов. Соотношения сторон: 16:9, 1:1, 9:16. "
        "Первый/последний кадр, edit, seed, adaptive и отключение звука не поддерживаются. "
        "Аудиореференс требует изображение или видео.",
        "4–30 seconds; 480p / 720p / 1080p; up to 10 images, 5 videos, 5 audios, 20 total. "
        "Required prompt: at most 20000 characters. Ratios: 16:9, 1:1, 9:16. No frames, edit, seed, "
        "adaptive ratio or silent output. Audio references need an image or video.",
    ),
}


def render_native_video_reference(
    lang: str, enabled_models: set[str], *, kling_draft_conversion: bool = False,
) -> str:
    parts = []
    for model in sorted(enabled_models & REVIEWED_VIDEO_MODELS):
        parts.append(f'<section><h3 id="{escape(model)}">{escape(model)}</h3>')
        parts.append("<p>" + escape(LIMITS[model][0 if lang == "ru" else 1]) + "</p>")
        for example in EXAMPLES[model]:
            if model == "kling-4.5-preview" and "draft_task" in example and not kling_draft_conversion:
                continue
            parts.append("<pre><code>POST /v1/videos/generations\n" +
                         escape(json.dumps(example, ensure_ascii=False, indent=2)) + "</code></pre>")
        if model == "kling-4.5-preview":
            if kling_draft_conversion:
                directions = (
                    "Для рендера в 1080p передайте только model и draft_task.id с request_id готового "
                    "черновика этого аккаунта в течение 7 дней. Параметры и длительность наследуются. "
                    "Один рендер на черновик; повторите прежний ключ идемпотентности, чтобы получить ту же задачу."
                    if lang == "ru" else
                    "To render a completed draft at 1080p, send only model and draft_task.id with its request_id "
                    "from your account within 7 days. Settings and duration carry over. One render per draft; "
                    "reuse the original idempotency key to recover the same job."
                )
                parts.append("<p>" + escape(directions) + "</p>")
            status = (
                "Сохраните request_id из ответа 202. Статус: GET /v1/videos/{request_id}. "
                "Когда задача готова, скачайте видео через GET /v1/videos/{request_id}/content."
                if lang == "ru" else
                "Save request_id from the 202 response. Status: GET /v1/videos/{request_id}. "
                "When the job completes, download through GET /v1/videos/{request_id}/content."
            )
            parts.append("<p>" + escape(status) + "</p></section>")
            continue
        media_billing_ru = (
            "Изображения отдельно не оплачиваются; аудиореференсы не поддерживаются."
            if model == "kling-4.0"
            else "Изображения и аудио отдельно не оплачиваются."
        )
        media_billing_en = (
            "Images have no extra fee; audio references are unsupported."
            if model == "kling-4.0"
            else "Images and audio have no extra fee."
        )
        ru = (
            "Передавайте референсы в виде HTTPS-ссылок. Средства на балансе партнёра предварительно не резервируются. "
            "Списание средств производится после успешной генерации по подтверждённому значению usage.billed_seconds. "
            f"{media_billing_ru} Один запрос — одно видео. "
            "Сохраните request_id из ответа HTTP 202 и проверяйте статус через GET /v1/videos/{request_id}; "
            "при статусе done скачайте результат через /v1/videos/{request_id}/content. При задержке ответа не "
            "повторяйте POST с новым ключом идемпотентности."
        )
        en = (
            "References are HTTPS URLs. No upfront hold is placed on partner funds. "
            f"Confirmed usage.billed_seconds determines the final charge. {media_billing_en} "
            "One request produces one video. Save request_id from HTTP 202, poll GET /v1/videos/{request_id}; "
            "on done download /v1/videos/{request_id}/content. Do not replay a slow POST with a new key."
        )
        parts.append("<p>" + escape(ru if lang == "ru" else en) + "</p>")
        if model.startswith("wan-"):
            parts.append("<p>" + escape(
                "Входные клипы: 1–15 сек, до 15 сек суммарно. Результат и видеореференсы вместе: до 30 сек."
                if lang == "ru" else
                "Input clips: 1–15 seconds, 15 total. Output and video references together: at most 30 seconds."
            ) + "</p>")
        parts.append("</section>")
    return "".join(parts)
