"""Native Gemini request and per-response billable usage.

The provider's OpenAI/Anthropic conversions omit billable cached tokens.
Never infer those counts from aggregate account statistics.
"""

from typing import Any


def _count(data, name, default=None):
    value = data.get(name, default)
    if type(value) is not int or value < 0:
        raise ValueError("invalid_usage")
    return value


def gemini_usage(usage):
    if not isinstance(usage, dict):
        raise ValueError("missing_usage")
    prompt = _count(usage, "promptTokenCount")
    cached = _count(usage, "cachedContentTokenCount", 0)
    candidates = _count(usage, "candidatesTokenCount", 0)
    thoughts = _count(usage, "thoughtsTokenCount", 0)
    total = _count(usage, "totalTokenCount")
    if cached > prompt or total != prompt + candidates + thoughts:
        raise ValueError("invalid_usage")
    if _count(usage, "toolUsePromptTokenCount", 0):
        # This billable dimension has not been reconciled independently.
        raise ValueError("unpriced_usage_dimension")
    return {
        "input_tokens": prompt - cached,
        "cached_input_tokens": cached,
        "cache_write_tokens": 0,
        "output_tokens": candidates + thoughts,
    }


def public_gemini_usage(usage):
    # Return only native token metadata; no provider pricing or account fields.
    fields = (
        "promptTokenCount", "cachedContentTokenCount", "candidatesTokenCount",
        "thoughtsTokenCount", "totalTokenCount", "toolUsePromptTokenCount",
    )
    return {name: usage[name] for name in fields if type(usage.get(name)) is int}


def _has_unreviewed_reference(value: Any) -> bool:
    if isinstance(value, list):
        return any(_has_unreviewed_reference(child) for child in value)
    if not isinstance(value, dict):
        return False
    if {"fileData", "file_data", "cachedContent", "cached_content"} & value.keys():
        return True
    return any(_has_unreviewed_reference(child) for child in value.values())


def validate_gemini_request(body, output_limit):
    # Native JSON is preserved; no lossy protocol conversion.
    if set(body) - {"model", "contents", "systemInstruction", "generationConfig", "safetySettings",
                    "tools", "toolConfig", "labels"}:
        raise ValueError("unsupported_generation_control")
    contents = body.get("contents")
    if not isinstance(contents, list) or not contents:
        raise ValueError("contents_required")
    if _has_unreviewed_reference(body):
        raise ValueError("unsupported_generation_control")
    for content in contents:
        if not isinstance(content, dict) or not isinstance(content.get("parts"), list) or not content["parts"]:
            raise ValueError("invalid_contents")
    config = body.get("generationConfig", {})
    if not isinstance(config, dict):
        raise ValueError("invalid_generation_config")
    maximum = config.get("maxOutputTokens", 8192)
    if type(maximum) is not int or not 1 <= maximum <= output_limit:
        raise ValueError("invalid_max_output_tokens")
    # Keep one candidate and text output until separate multimodal output
    # accounting has been verified. Inline image inputs remain native.
    count = config.get("candidateCount", 1)
    if type(count) is not int or count != 1 or config.get("responseModalities", ["TEXT"]) != ["TEXT"]:
        raise ValueError("unsupported_generation_control")
    thinking = config.get("thinkingConfig", {})
    if not isinstance(thinking, dict):
        raise ValueError("invalid_generation_config")
    if "thinkingBudget" in thinking and (
        type(thinking["thinkingBudget"]) is not int or not -1 <= thinking["thinkingBudget"] <= output_limit
    ):
        raise ValueError("invalid_generation_config")


def gemini_output_reserve(body):
    config = body.get("generationConfig", {})
    return config.get("maxOutputTokens", 8192) + max(8192, config.get("thinkingConfig", {}).get("thinkingBudget", 0))
