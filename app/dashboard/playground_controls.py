"""Public form controls derived from the native inference contract."""

from app.contracts.registry import (
    GPT_63_ASTRA,
    KLING_MODELS,
    MODELS,
    TEXT_OUTPUT_LIMITS,
    image_output_limit,
    image_reference_limit,
    nano_aspect_ratios,
    video_aspect_ratios,
    video_default_resolution,
    video_duration_limits,
    video_reference_limits,
)


def playground_controls(model):
    entry = MODELS[model]
    category = entry["category"]
    if category == "chat":
        controls = {"max_tokens": TEXT_OUTPUT_LIMITS.get(model, 10_000_000)}
        if model == GPT_63_ASTRA:
            controls["chat_token_field"] = "max_completion_tokens"
        return controls
    tiers = [tier["label"] for tier in entry["procurement"].get("tiers", [])]
    if category == "image":
        profile = entry.get("image", {})
        controls = {
            "n": {"max": image_output_limit(model)},
            "references": {"images": image_reference_limit(model)},
        }
        for field in ("aspect_ratios", "default_aspect_ratio", "quality", "default_quality",
                      "response_formats", "frame"):
            if field in profile:
                controls[field] = profile[field]
        if model.startswith("nano-") and not profile:
            controls["aspect_ratios"] = sorted(nano_aspect_ratios(model))
            controls["default_aspect_ratio"] = "1:1"
        if not profile or "resolution" in profile["request_fields"]:
            controls["resolutions"] = profile.get("resolutions", tiers)
            controls["default_resolution"] = profile.get("default_resolution", controls["resolutions"][0])
        return controls

    low, high = video_duration_limits(model)
    fields = ("reference_images", "reference_videos", "reference_audios")
    limits = video_reference_limits(model)
    refs = {field: count for field, count in zip(fields, limits[:3], strict=True) if count}
    if not entry.get("video_text_profile") and model not in KLING_MODELS and model != "wan-3-prime":
        refs.update(start_image=1, end_image=1)
    return {
        "resolutions": tiers,
        "default_resolution": video_default_resolution(model),
        "duration": {"min": low, "max": high},
        "aspect_ratios": sorted(video_aspect_ratios(model)),
        "reference_aspect_ratios": sorted(video_aspect_ratios(model, refs=True)),
        "frame_aspect_ratios": sorted(video_aspect_ratios(model, start=True)),
        "references": refs,
        "reference_total": limits[3],
    }
