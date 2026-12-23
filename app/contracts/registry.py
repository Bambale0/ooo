"""Native protocol contracts. Economic dimensions are validated before any charge.

Protocol-specific fields (tools, thinking, structured output, etc.) are preserved:
ArgoLink remains authoritative for the underlying model's semantic validation.
"""

import copy
import json
import re
from decimal import Decimal
from importlib.resources import files
from typing import Any

CATALOG = json.loads(files("app.contracts").joinpath("catalog.json").read_text(), parse_float=Decimal)
OBSERVATIONS = json.loads(files("app.contracts").joinpath("observations.json").read_text())
TEXT_PROTOCOLS = {"responses", "chat/completions", "messages"}
GEMINI_PROTOCOL = "gemini/generateContent"
TEXT_BILLING_PROTOCOLS = TEXT_PROTOCOLS | {GEMINI_PROTOCOL}
IMAGE_PROTOCOLS = {"images/generations", "images/edits"}
VIDEO_PROTOCOL = "videos/generations"
HAPPYWAN_MODEL = "happywan"
PROTOCOLS = TEXT_BILLING_PROTOCOLS | IMAGE_PROTOCOLS | {VIDEO_PROTOCOL}
MODELS = CATALOG["models"]
OPERATOR_BLOCKLIST = frozenset(CATALOG.get("operator_blocklist", ()))
SEEDANCE = {name for name in MODELS if name.startswith("seedance-")}
# Limit profile shared by Seedance 2.5 and its self-developed variants. Compared by
# family membership so a newly contracted variant cannot silently inherit the 2.0
# limits (15s, 9 references, audio-needs-visual) that differ from the provider card.
SEEDANCE_25_FAMILY = {"seedance-2.5", "seedance-2.5-self-developed-nsfw", "seedance-2.5-flash"}
SEEDANCE_26 = "seedance-2.6"
SEEDANCE_26_FLASH = "seedance-2.6-flash"
SEEDANCE_26_FAMILY = {SEEDANCE_26, SEEDANCE_26_FLASH}
SEEDANCE_LONG_FAMILY = SEEDANCE_25_FAMILY | SEEDANCE_26_FAMILY
KLING_MODELS = {"kling-4.0"}
KLING_PREVIEW = "kling-4.5-preview"
KLING_PREVIEW_RATIOS = {"21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}
# Reviewed model-specific limit; do not impose it on unrelated text models.
TEXT_OUTPUT_LIMITS = {
    "qwen3.8-max": 131_072,
    **{slug: entry["max_output_tokens"] for slug, entry in MODELS.items() if "max_output_tokens" in entry},
}


def request_warnings(body: dict[str, Any]) -> tuple[str, ...]:
    """Static compatibility notices; never echo client values or rewrite controls."""
    if body.get("model") != "qwen3.8-max":
        return ()
    warnings = []
    if any(key in body for key in ("enable_thinking", "thinking_budget", "reasoning_effort", "thinking")) or (
        isinstance(body.get("reasoning"), dict) and "effort" in body["reasoning"]
    ):
        warnings.append("thinking_controls_ignored")
    if "service_tier" in body:
        warnings.append("service_tier_unsupported")
    return tuple(warnings)


def contract(model: str, protocol: str) -> dict[str, Any]:
    entry = MODELS.get(model)
    if entry is None:
        raise ValueError("unknown_model_contract")
    expected = "chat" if protocol in TEXT_BILLING_PROTOCOLS else "image" if protocol in IMAGE_PROTOCOLS else "video"
    if protocol not in PROTOCOLS or entry["category"] != expected:
        raise ValueError("model_protocol_mismatch")
    if protocol == GEMINI_PROTOCOL and protocol not in entry.get("allowed_protocols", ()):
        raise ValueError("model_protocol_mismatch")
    if entry.get("allowed_protocols") and protocol not in entry["allowed_protocols"]:
        raise ValueError("model_protocol_mismatch")
    return entry


def integer(value: Any, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"invalid_{name}")
    return value


def image_output_limit(model: str) -> int:
    profile = MODELS[model].get("image")
    if profile:
        return profile["max_outputs"]
    return 7 if model.startswith("gpt-image") else 4 if model.startswith("nano-") else 10


def nano_aspect_ratios(model: str) -> set[str]:
    ratios = {"1:1", "16:9", "9:16", "4:3", "3:4"}
    if model in {"nano-banana-pro", "nano-banana-2.1"}:
        ratios |= {"3:2", "2:3", "5:4", "4:5", "21:9"}
    if model == "nano-banana-2.1":
        ratios |= {"1:4", "4:1", "1:8", "8:1"}
    return ratios


def image_reference_limit(model: str, *, multipart: bool = False) -> int:
    profile = MODELS.get(model, {}).get("image")
    if profile:
        return profile["max_references"]
    if model.startswith("gpt-image"):
        return 16
    if model in {"nano-banana-pro", "nano-banana-2.1"}:
        return 14
    return 1 if multipart and not model.startswith("nano-") else 3


def _contains_video_input(value: Any) -> bool:
    """Inspect media structure, not words in messages or tool schemas."""
    if isinstance(value, list):
        return any(_contains_video_input(item) for item in value)
    if not isinstance(value, dict):
        return False
    if value.get("type") in {"video_url", "input_video", "video"}:
        return True
    if "video_url" in value or "input_video" in value:
        return True
    return any(_contains_video_input(item) for item in value.values())


def validate_request(protocol: str, original: dict[str, Any], *, multipart: bool = False) -> dict[str, Any]:
    """Return a copy without dropping or injecting provider request controls."""
    body = copy.deepcopy(original)
    model = body.get("model")
    if not isinstance(model, str):
        raise ValueError("model_required")
    contract(model, protocol)
    if protocol == GEMINI_PROTOCOL:
        from app.contracts.gemini import validate_gemini_request

        validate_gemini_request(body, TEXT_OUTPUT_LIMITS[model])
        return body
    if protocol in TEXT_PROTOCOLS:
        required = "input" if protocol == "responses" else "messages"
        if required not in body:
            raise ValueError(f"{required}_required")
        # Alibaba Qwen3.8-Max can parse video natively, but the reviewed
        # ArgoLink route rejects official type=video_url/fps requests with
        # HTTP 400 ("model does not support capability: video"), 2026-10-15.
        # Fail before partner funds are reserved, and never silently turn
        # a video into text/stills. Qwen4-Max upstream advertises text/images
        # only; reviewed smoke exercised timestamped image parts, not raw video.
        # Remove only after an upstream live smoke.
        if model in {"qwen3.8-max", "qwen4-max"} and _contains_video_input(body[required]):
            raise ValueError("video_input_unavailable")
        for key in ("max_tokens", "max_completion_tokens", "max_output_tokens"):
            if key in body:
                integer(body[key], key, 1, TEXT_OUTPUT_LIMITS.get(model, 10_000_000))
        if protocol == "messages" and "max_tokens" not in body:
            raise ValueError("max_tokens_required")
        if "stream" in body and not isinstance(body["stream"], bool):
            raise ValueError("invalid_stream")
        return body
    if not isinstance(body.get("prompt", ""), str):
        raise ValueError("invalid_prompt")
    if protocol in IMAGE_PROTOCOLS:
        if MODELS[model].get("token_image"):
            from app.contracts.token_image import validate_token_image

            validate_token_image(body, multipart=multipart)
            return body
        profile = MODELS[model].get("image")
        integer(body.get("n", 1), "n", 1, image_output_limit(model))
        if not body.get("prompt", "").strip():
            raise ValueError("prompt_required")
        if "images" in body:
            refs = body["images"]
            if not isinstance(refs, list) or not 1 <= len(refs) <= image_reference_limit(model):
                raise ValueError("invalid_reference_images")
        if profile:
            from app.contracts.image_profiles import validate_profile_request

            validate_profile_request(protocol, body, profile, multipart=multipart)
        if model.startswith("nano-") and not profile:
            if body.get("response_format", "b64_json") != "b64_json":
                raise ValueError("unsupported_response_format")
            if model == "nano-banana-2.1" and "size" in body:
                # The reviewed model contract prices the resolution control.
                raise ValueError("unsupported_size")
            if body.get("aspect_ratio", "1:1") not in nano_aspect_ratios(model):
                raise ValueError("unsupported_aspect_ratio")
        # Derived from the reviewed contract tiers rather than a per-model literal,
        # so a newly contracted model cannot silently lose a resolution the provider
        # actually serves (or gain one it rejects).
        resolutions = {tier["label"].lower() for tier in MODELS[model]["procurement"]["tiers"]}
        if not model.startswith("gpt-image") and image_resolution(body).lower() not in resolutions:
            raise ValueError("unsupported_resolution")
        image_tier(body)
        return body
    validate_video(body)
    return body


def image_resolution(body: dict[str, Any]) -> str:
    profile = MODELS.get(body.get("model"), {}).get("image", {})
    if profile.get("custom_size") and "size" in body:
        # A reviewed flat per-image cost applies at both tiers. For custom
        # sizes use a deterministic pixel-area bucket, not a fictional 4K row.
        width, height = (int(side) for side in body["size"].split("x"))
        return "1K" if width * height <= profile["custom_size"]["one_k_max_pixels"] else "2K"
    default = profile.get("default_resolution", "1K")
    return str(body.get("resolution", default)).upper()


def image_tier(body: dict[str, Any]) -> str:
    if MODELS.get(body.get("model"), {}).get("image", {}).get("custom_size"):
        return image_resolution(body)
    size = body.get("size", "auto")
    if size != "auto":
        try:
            dimensions = [int(part) for part in size.split("x")]
        except (ValueError, AttributeError) as exc:
            raise ValueError("invalid_size") from exc
        if len(dimensions) != 2 or min(dimensions) <= 0:
            raise ValueError("invalid_size")
        edge = max(dimensions)
        return "1K" if edge <= 1024 else "2K" if edge <= 2048 else "4K"
    return image_resolution(body)


def _alias(body: dict, canonical: str, alias: str) -> Any:
    if canonical in body and alias in body and body[canonical] != body[alias]:
        raise ValueError("conflicting_media_aliases")
    return body.get(canonical, body.get(alias))


def normalized_video(body: dict[str, Any]) -> dict[str, Any]:
    """Resolve aliases only for validation/accounting; forward the original wire body."""
    result = copy.deepcopy(body)
    for canonical, alias in (("duration", "seconds"), ("aspect_ratio", "ratio")):
        value = _alias(body, canonical, alias)
        if value is not None:
            result[canonical] = value
    for canonical, alias in (
        ("reference_images", "image_urls"),
        ("reference_videos", "video_urls"),
        ("reference_audios", "audio_urls"),
    ):
        if canonical in body and alias in body:
            raise ValueError("conflicting_media_aliases")
        if alias in body:
            result[canonical] = [{"url": url} for url in body[alias]]
    for canonical, alias in (("start_image", "image_url"), ("end_image", "end_image_url")):
        if canonical in body and alias in body:
            raise ValueError("conflicting_media_aliases")
        if alias in body:
            result[canonical] = {"url": body[alias]}
    if "frame_images" in body:
        if any(field in result for field in ("start_image", "end_image")):
            raise ValueError("conflicting_media_aliases")
        for frame in body["frame_images"]:
            key = {"first_frame": "start_image", "last_frame": "end_image"}.get(frame.get("frame_type"))
            if key is None or key in result:
                raise ValueError("invalid_frame_images")
            result[key] = {"url": frame.get("url")}
    if "input_references" in body:
        if any(field in result for field in ("reference_images", "reference_videos", "reference_audios")):
            raise ValueError("conflicting_media_aliases")
        for ref in body["input_references"]:
            kind = ref.get("type")
            field = {
                "image_url": "reference_images",
                "video_url": "reference_videos",
                "audio_url": "reference_audios",
            }.get(kind)
            if field is None:
                raise ValueError("invalid_input_references")
            value = ref.get(kind)
            result.setdefault(field, []).append({"url": value if isinstance(value, str) else value.get("url")})
    if "size" in body:
        try:
            w, h = (int(part) for part in body["size"].split("x"))
            if min(w, h) <= 0:
                raise ValueError
        except (ValueError, AttributeError) as exc:
            raise ValueError("invalid_size") from exc
        tier = "480p" if min(w, h) < 720 else "720p" if min(w, h) < 1080 else "1080p" if min(w, h) < 2160 else "4k"
        if body.get("model") == KLING_PREVIEW:
            if min(w, h) not in {480, 1080}:
                raise ValueError("unsupported_resolution")
            tier = f"{min(w, h)}p"
        if body.get("model") == "minimax-h3":
            # The provider documents 1366x768, but does not specify the 2k
            # short-side mapping. An explicit tier removes billing ambiguity.
            tier = body.get("resolution", "768p" if min(w, h) == 768 else None)
            if tier is None:
                raise ValueError("explicit_resolution_required_for_minimax_size")
        ratios = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
        ratio = min(ratios, key=lambda r: abs(w / h / (int(r.split(":")[0]) / int(r.split(":")[1])) - 1))
        if abs(w / h / (int(ratio.split(":")[0]) / int(ratio.split(":")[1])) - 1) > 0.03:
            raise ValueError("unsupported_size_ratio")
        if result.get("resolution", tier) != tier or result.get("aspect_ratio", ratio) != ratio:
            raise ValueError("conflicting_size")
        result.update(resolution=tier, aspect_ratio=ratio)
    return result


def _video_families(model):
    wan = model in {"wan-3", "wan-3-prime", HAPPYWAN_MODEL}
    return model in SEEDANCE, model in KLING_MODELS, model == "minimax-h3", wan


def video_default_resolution(model):
    if model == KLING_PREVIEW:
        return "1080p"
    profile = MODELS[model].get("video_text_profile")
    if profile:
        return profile["default_resolution"]
    return "768p" if model == "minimax-h3" else "720p"


def video_duration_limits(model):
    if model == KLING_PREVIEW:
        return 4, 45
    profile = MODELS[model].get("video_text_profile")
    if profile:
        return profile["min_duration"], profile["max_duration"]
    seedance, kling, minimax, wan = _video_families(model)
    url_video = seedance or kling or minimax or wan
    if model == HAPPYWAN_MODEL:
        return 2, 45
    maximum = 30 if model in SEEDANCE_LONG_FAMILY or kling or wan else 15
    minimum = 2 if model == "wan-3" else 3 if kling else 4 if url_video else 1
    return minimum, maximum


def video_reference_limits(model):
    if model == KLING_PREVIEW:
        return (0, 0, 0, 0)
    if model == HAPPYWAN_MODEL:
        return (50, 10, 10, 70)
    if MODELS[model].get("video_text_profile"):
        return (0, 0, 0, 0)
    seedance, kling, minimax, wan = _video_families(model)
    return (
        (10, 5, 5, 20)
        if model in {"seedance-2.5-flash", SEEDANCE_26_FLASH}
        else (30, 10, 10, 50)
        if model in SEEDANCE_LONG_FAMILY
        else (9, 3, 3, 12)
        if minimax
        else (9, 3, 3, 12)
        if seedance
        else (10, 5, 0, 15)
        if kling
        else (10, 5, 5, 20)
        if wan
        else (7, 0, 0, 7)
    )


def video_aspect_ratios(model, *, refs=False, start=False, edit=False):
    if model == KLING_PREVIEW:
        return set() if refs or edit else set(KLING_PREVIEW_RATIOS)
    profile = MODELS[model].get("video_text_profile")
    if profile:
        return set() if refs or start or edit else set(profile["aspect_ratios"])
    seedance, kling, minimax, wan = _video_families(model)
    prime = model == "wan-3-prime"
    url_video = seedance or kling or minimax or wan
    ratios = {"1:1", "16:9", "9:16", "4:3", "3:4"}
    ratios |= {"21:9"} if url_video else set() if wan else {"3:2", "2:3"}
    if kling:
        ratios = {"21:9", "16:9", "1:1", "9:16"} | ({"adaptive"} if refs else set())
    if seedance and start:
        ratios = {"adaptive"} if model in SEEDANCE_LONG_FAMILY else ratios | {"adaptive"}
    if edit:
        ratios = {"adaptive"}
    if minimax and (refs or start):
        ratios.add("adaptive")
    if wan:
        ratios = {"16:9", "1:1", "9:16"} if prime else ratios | {"21:9", "adaptive"}
    return ratios


def _validate_kling_preview(original: dict[str, Any], body: dict[str, Any]) -> None:
    from urllib.parse import urlsplit

    if "draft_task" in body:
        task = body["draft_task"]
        if (
            set(original) != {"model", "draft_task"} or not isinstance(task, dict)
            or set(task) != {"id"} or not isinstance(task["id"], str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", task["id"])
        ):
            raise ValueError("invalid_draft_request")
        return
    allowed = {
        "model", "prompt", "duration", "seconds", "resolution", "aspect_ratio", "ratio", "size",
        "n", "generate_audio", "draft", "start_image", "end_image", "watermark",
    }
    if set(original) - allowed or ("watermark" in body and body["watermark"] is not False):
        raise ValueError("unsupported_generation_control")
    if any({a, b} <= original.keys() for a, b in (("duration", "seconds"), ("aspect_ratio", "ratio"))):
        raise ValueError("conflicting_media_aliases")
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt_required")
    if len(prompt.encode("utf-8")) > 40_000:
        raise ValueError("prompt_too_long")
    integer(body.get("duration", 5), "duration", *video_duration_limits(KLING_PREVIEW))
    integer(body.get("n", 1), "n", 1, 1)
    if "draft" in body and body["draft"] is not True:
        raise ValueError("invalid_draft_request")
    tier = "480p" if body.get("draft") is True else "1080p"
    if body.get("resolution", tier) != tier:
        raise ValueError("unsupported_resolution")
    if body.get("aspect_ratio", "16:9") not in KLING_PREVIEW_RATIOS:
        raise ValueError("unsupported_aspect_ratio")
    if "generate_audio" in body and not isinstance(body["generate_audio"], bool):
        raise ValueError("invalid_generate_audio")
    if "end_image" in body and "start_image" not in body:
        raise ValueError("start_image_required")
    for field in ("start_image", "end_image"):
        if field not in body:
            continue
        frame = body[field]
        if not isinstance(frame, dict) or set(frame) != {"url"} or not isinstance(frame["url"], str):
            raise ValueError("invalid_media_reference")
        url = urlsplit(frame["url"])
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("invalid_media_reference")


def validate_video(original: dict[str, Any]) -> None:
    from urllib.parse import urlsplit

    body = normalized_video(original)
    model = body["model"]
    if model == KLING_PREVIEW:
        _validate_kling_preview(original, body)
        return
    profile = MODELS[model].get("video_text_profile")
    if profile:
        # Only the reviewed text mode is available. Reference/extension
        # accounting and special wire controls must not fall through to legacy defaults.
        allowed = {"model", "prompt", "duration", "seconds", "resolution", "aspect_ratio", "ratio", "n",
                   "generate_audio"}
        if set(original) - allowed:
            raise ValueError("unsupported_generation_control")
        prompt = body.get("prompt", "")
        if not prompt.strip():
            raise ValueError("prompt_required")
        maximum = profile.get("max_prompt_chars")
        if maximum is not None and len(prompt) > maximum:
            raise ValueError("prompt_too_long")
        integer(body.get("duration", profile["default_duration"]), "duration",
                profile["min_duration"], profile["max_duration"])
        integer(body.get("n", 1), "n", 1, 1)
        if body.get("resolution", profile["default_resolution"]) not in {
            t["label"] for t in MODELS[model]["procurement"]["tiers"]
        }:
            raise ValueError("unsupported_resolution")
        if body.get("aspect_ratio", profile["default_aspect_ratio"]) not in profile["aspect_ratios"]:
            raise ValueError("unsupported_aspect_ratio")
        if "generate_audio" in body and not isinstance(body["generate_audio"], bool):
            raise ValueError("invalid_generate_audio")
        return
    seedance = model in SEEDANCE
    kling = model in KLING_MODELS
    minimax = model == "minimax-h3"
    wan = model in {"wan-3", "wan-3-prime", HAPPYWAN_MODEL}
    prime = model == "wan-3-prime"
    url_video = seedance or kling or minimax or wan
    draft_task = body.get("draft_task")
    if "draft_task" in body:
        if (
            model != "seedance-2.5"
            or set(body) != {"model", "draft_task"}
            or not isinstance(draft_task, dict)
            or set(draft_task) != {"id"}
            or not isinstance(draft_task.get("id"), str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", draft_task["id"])
        ):
            raise ValueError("invalid_draft_request")
        return
    task_type = body.get("omni_reference_task_type", "auto")
    draft = body.get("draft")
    if "draft" in body and (
        model != "seedance-2.5"
        or draft is not True
        or task_type not in {"auto", "reference"}
        or body.get("resolution", "480p") != "480p"
    ):
        raise ValueError("invalid_draft_request")
    minimum, maximum = video_duration_limits(model)
    edit = task_type == "edit"
    extend = task_type == "extend"
    if edit and model in {"wan-3", HAPPYWAN_MODEL}:
        if any(key in body for key in ("duration", "aspect_ratio", "size")):
            raise ValueError("invalid_edit_request")
    elif edit and (
        model not in SEEDANCE_25_FAMILY
        or not isinstance(body.get("duration", -1), int)
        or body.get("duration", -1) != -1
        or body.get("aspect_ratio", "adaptive") != "adaptive"
    ):
        raise ValueError("invalid_edit_request")
    if extend and (
        model != "seedance-2.5"
        or "aspect_ratio" in body
        or "size" in original
    ):
        raise ValueError("invalid_extend_request")
    if not edit:
        integer(body.get("duration", 5), "duration", minimum, maximum)
    integer(body.get("n", 1), "n", 1, 1)
    resolutions = {t["label"] for t in MODELS[model]["procurement"]["tiers"]}
    if body.get("resolution", "768p" if minimax else "720p") not in resolutions:
        raise ValueError("unsupported_resolution")
    ref_fields = ("reference_images", "reference_videos", "reference_audios")
    counts = []
    limits = video_reference_limits(model)
    refs = []
    for field, limit in zip(ref_fields, limits, strict=False):
        items = body.get(field, [])
        if not isinstance(items, list) or len(items) > limit:
            raise ValueError("reference_limit_exceeded")
        counts.append(len(items))
        refs.extend(items)
    if sum(counts) > limits[3]:
        raise ValueError("reference_limit_exceeded")
    if edit and model in {"seedance-2.5", "seedance-2.5-flash"} and (counts[1] != 1 or counts[2] or "size" in original):
        raise ValueError("edit_requires_single_video")
    if extend and not counts[1]:
        raise ValueError("extend_requires_video")
    audio_needs_visual = (seedance and model not in SEEDANCE_25_FAMILY) or minimax or prime
    if audio_needs_visual and counts[2] and not (counts[0] or counts[1]):
        raise ValueError("audio_requires_visual_reference")
    start = body.get("start_image", body.get("image"))
    end = body.get("end_image")
    if kling and (start or end):
        raise ValueError("frames_not_supported")
    if (start and refs) or (end and not start) or ((edit or extend) and (start or not counts[1])):
        raise ValueError("conflicting_media_inputs")
    if prime and (start or end):
        raise ValueError("frames_not_supported")
    if minimax and start and body.get("aspect_ratio", "adaptive") != "adaptive":
        raise ValueError("frame_aspect_ratio_is_derived_from_input")
    if not url_video and not wan and counts[0] and body.get("resolution") == "1080p":
        raise ValueError("reference_resolution_not_supported")
    ratios = video_aspect_ratios(model, refs=bool(refs), start=bool(start), edit=edit)
    if "aspect_ratio" in body and body["aspect_ratio"] not in ratios:
        raise ValueError("unsupported_aspect_ratio")
    prompt = body.get("prompt", "")
    if (not prompt.strip() and not (refs or start)) or ((edit or extend or wan or minimax) and not prompt.strip()):
        raise ValueError("prompt_required")
    if (kling or model in SEEDANCE_26_FAMILY) and not prompt.strip():
        raise ValueError("prompt_required")
    if (seedance and len(prompt.encode()) > 40000) or (wan and len(prompt) > 20000) or (minimax and len(prompt) > 7000):
        raise ValueError("prompt_too_long")
    if model in SEEDANCE_26_FAMILY and len(prompt) > 15_000:
        raise ValueError("prompt_too_long")
    if kling and len(prompt) > (26000 if prompt.isascii() else 11000):
        raise ValueError("prompt_too_long")
    if url_video:
        if len(json.dumps(original, ensure_ascii=False, separators=(",", ":")).encode()) >= 1024 * 1024:
            raise ValueError("video_body_too_large")
        # Wan 3 supports explicit seed and silent video; Prime does not.
        if model in {"wan-3", HAPPYWAN_MODEL}:
            if "seed" in body and model == HAPPYWAN_MODEL:
                raise ValueError("unsupported_generation_control")
            if "seed" in body:
                integer(body["seed"], "seed", 0, 4294967295)
            if "generate_audio" in body and not isinstance(body["generate_audio"], bool):
                raise ValueError("invalid_generate_audio")
            if body.get("watermark") is True:
                raise ValueError("unsupported_generation_control")
        elif kling:
            if "generate_audio" in body and not isinstance(body["generate_audio"], bool):
                raise ValueError("invalid_generate_audio")
            if "seed" in body or body.get("watermark") is True:
                raise ValueError("unsupported_generation_control")
        else:
            # Only these reviewed variants accept a silent result.
            can_mute = model in {"seedance-2.5", "seedance-2.5-flash"} | SEEDANCE_26_FAMILY
            if (
                can_mute
                and "generate_audio" in body
                and not isinstance(body["generate_audio"], bool)
            ):
                raise ValueError("invalid_generate_audio")
            if (
                "seed" in body
                or body.get("watermark") is True
                or (body.get("generate_audio") is False and not can_mute)
            ):
                raise ValueError("unsupported_generation_control")
        if task_type not in {"auto", "reference", "edit", "extend"}:
            raise ValueError("unsupported_task_type")
        for ref in [*refs, *([start] if start else []), *([end] if end else [])]:
            if not isinstance(ref, dict) or not isinstance(ref.get("url"), str):
                raise ValueError("invalid_media_reference")
            url = urlsplit(ref["url"])
            if url.scheme != "https" or not url.hostname or url.username or url.password:
                raise ValueError("invalid_media_reference")


def video_reserve_seconds(original: dict[str, Any]) -> int:
    body = normalized_video(original)
    model = body["model"]
    profile = MODELS[model].get("video_text_profile")
    if profile:
        return int(body.get("duration", profile["default_duration"]))
    refs = body.get("reference_videos", [])
    output = (
        (45 if model in {HAPPYWAN_MODEL, KLING_PREVIEW} else 30)
        if body.get("omni_reference_task_type") == "edit" or "draft_task" in body
        else int(body.get("duration", 5))
    )
    # Provider validates actual media lengths. Reserve the documented upper bound,
    # never trust a client-supplied duration for billable input media.
    ref_bound = 30 if model in SEEDANCE_LONG_FAMILY or model in KLING_MODELS else 15
    if model == HAPPYWAN_MODEL:
        return output + (45 if refs else 0)
    if model in {"wan-3", "wan-3-prime"} and refs:
        return min(30, output + ref_bound)
    return output + (ref_bound if refs else 0)
