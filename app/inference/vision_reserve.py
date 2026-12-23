"""Conservative admission bounds for reviewed, self-contained vision requests.

Only pure inline still-image messages qualify. The provider receives the original
body; actual charges continue to come exclusively from confirmed usage.
"""

import base64
import io
import json

from PIL import Image

# OpenAI and the upstream GPT 6.2 Sol model card specify 922,000 maximum input
# tokens, but do not publish a model-specific image patch multiplier. Do not
# guess a cheaper per-image amount: keep the entire documented input ceiling.
_GPT_INPUT_LIMIT = 922_000
# Alibaba's OpenAI-compatible API documents a hard 16,777,216-pixel processed
# image limit for both Qwen Max generations; its vision guide bills one token
# per 32x32 pixels plus the two vision delimiters. Use the maximum per image,
# never a low-detail estimate, even for an actual 64x64 image.
_QWEN_IMAGE_LIMIT = 16_777_216 // (32 * 32) + 2
_MAX_INLINE_BYTES = 16 * 1024 * 1024
_MAX_IMAGES = 32
_ALLOWED_ROLES = {"system", "developer", "user", "assistant"}
_TOP_LEVEL = {
    "model", "input", "messages", "stream", "max_tokens", "max_completion_tokens", "max_output_tokens",
    "reasoning", "reasoning_effort", "enable_thinking", "thinking_budget", "text", "response_format",
    "service_tier", "temperature", "top_p", "n", "store",
}


def _verified_still(url):
    if not isinstance(url, str) or len(url) > _MAX_INLINE_BYTES:
        return False
    prefix, sep, encoded = url.partition(",")
    if not sep or prefix not in {
        "data:image/jpeg;base64", "data:image/png;base64", "data:image/webp;base64",
    }:
        return False
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            expected = {"data:image/jpeg;base64": "JPEG", "data:image/png;base64": "PNG",
                        "data:image/webp;base64": "WEBP"}[prefix]
            if (
                image.format != expected or getattr(image, "n_frames", 1) != 1
                or not (0 < image.width * image.height <= 16_777_216)
            ):
                return False
            image.verify()
    except Exception:
        # A decoder error only disables this optimization. The unchanged
        # request still reaches the original conservative admission path.
        return False
    return True


def verified_inline_vision_bound(protocol, body):
    """Return a reviewed bound or None, leaving existing opaque fallback intact."""
    model = body.get("model")
    if protocol == "responses" and model == "gpt-6.2-sol":
        message_key, text_type, image_type = "input", "input_text", "input_image"
    elif protocol == "chat/completions" and model in {"qwen3.8-max", "qwen4-max"}:
        message_key, text_type, image_type = "messages", "text", "image_url"
    else:
        return None
    if set(body) - _TOP_LEVEL or type(body.get("n", 1)) is not int or body.get("n", 1) != 1:
        return None
    if ({"input", "messages"} - {message_key}) & body.keys():
        return None
    # Reject anything that can retrieve hidden context or include additional
    # opaque data from this cheaper estimate, not from inference itself.
    if "reasoning" in body and (
        not isinstance(body["reasoning"], dict) or set(body["reasoning"]) - {"effort"}
        or not isinstance(body["reasoning"].get("effort"), str)
    ):
        return None
    if "text" in body and body["text"] != {"format": {"type": "json_object"}}:
        return None
    if "response_format" in body and body["response_format"] != {"type": "json_object"}:
        return None
    for key, value in body.items():
        if key not in {message_key, "reasoning", "text", "response_format"} and not isinstance(
            value, (str, int, float, bool, type(None))
        ):
            return None
    messages = body.get(message_key)
    if not isinstance(messages, list):
        return None
    sanitized = []
    count, total = 0, 0
    for message in messages:
        if (
            not isinstance(message, dict) or set(message) - {"role", "type", "content"}
            or not isinstance(message.get("role"), str) or message["role"] not in _ALLOWED_ROLES
            or message.get("type", "message") != "message"
        ):
            return None
        content = message.get("content")
        if isinstance(content, str):
            sanitized.append(message)
            continue
        if not isinstance(content, list):
            return None
        parts = []
        for part in content:
            if not isinstance(part, dict):
                return None
            if part.get("type") == text_type and set(part) == {"type", "text"} and isinstance(part.get("text"), str):
                parts.append(part)
                continue
            if part.get("type") != image_type or set(part) - {"type", "image_url", "detail"}:
                return None
            if "detail" in part and not isinstance(part["detail"], str):
                return None
            image_url = part.get("image_url")
            if protocol == "chat/completions":
                if not isinstance(image_url, dict) or set(image_url) - {"url", "detail"}:
                    return None
                if "detail" in image_url and not isinstance(image_url["detail"], str):
                    return None
                url = image_url.get("url")
            else:
                url = image_url
            if not isinstance(url, str):
                return None
            count += 1
            total += len(url)
            if count > _MAX_IMAGES or total > _MAX_INLINE_BYTES or not _verified_still(url):
                return None
            parts.append({**part, "image_url": {"url": ""} if protocol == "chat/completions" else ""})
        sanitized.append({**message, "content": parts})
    if not count:
        return None
    if model == "gpt-6.2-sol":
        return _GPT_INPUT_LIMIT
    # Serialized non-image bytes are deliberately an overestimate of text token
    # count, with the established envelope overhead retained. Do not count
    # base64 bytes as text tokens in verified image slots.
    text_bound = len(json.dumps({**body, message_key: sanitized}).encode()) + 4096
    return text_bound + count * _QWEN_IMAGE_LIMIT
