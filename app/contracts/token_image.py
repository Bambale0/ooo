"""Initial token-priced image contract; never infer billable tokens from pixels."""

TOKEN_IMAGE_PRICE_FIELDS = {
    "input_tokens": "input_per_million",
    "cached_input_tokens": "cached_input_per_million",
    "image_input_tokens": "image_input_per_million",
    "image_output_tokens": "image_output_per_million",
}


def validate_token_image(body: dict, *, multipart: bool = False) -> None:
    allowed = {"model", "prompt", "size", "quality", "n", "response_format"}
    if multipart or set(body) - allowed:
        raise ValueError("unsupported_generation_control")
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode()) > 4096:
        raise ValueError("invalid_prompt")
    if body.get("size") != "1024x1024" or body.get("quality") != "low":
        raise ValueError("unsupported_generation_control")
    n = body.get("n", 1)
    if type(n) is not int or n != 1 or body.get("response_format") != "b64_json":
        raise ValueError("unsupported_generation_control")


def token_image_usage(usage: dict) -> dict[str, int]:
    if not isinstance(usage, dict):
        raise ValueError("missing_usage")

    def count(source, key, default=None):
        if not isinstance(source, dict):
            raise ValueError("invalid_usage")
        value = source.get(key, default)
        if type(value) is not int or value < 0:
            raise ValueError("invalid_usage")
        return value

    inputs = count(usage, "input_tokens")
    outputs = count(usage, "output_tokens")
    input_details = usage.get("input_tokens_details")
    output_details = usage.get("output_tokens_details")
    text = count(input_details, "text_tokens")
    image_input = count(input_details, "image_tokens")
    cached = count(input_details, "cached_tokens", 0)
    image_output = count(output_details, "image_tokens")
    output_text = count(output_details, "text_tokens")
    if (
        inputs != text + image_input or outputs != image_output + output_text
        or count(usage, "total_tokens") != inputs + outputs
        or cached > text or image_input != 0 or output_text != 0 or image_output <= 0
    ):
        raise ValueError("invalid_usage")
    return {
        "input_tokens": text - cached,
        "cached_input_tokens": cached,
        "image_input_tokens": image_input,
        "image_output_tokens": image_output,
    }
