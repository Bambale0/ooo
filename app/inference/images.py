import base64
import io

from PIL import Image

from app.contracts.registry import MODELS, image_resolution
from app.infrastructure.config import get_settings


class ImageResultDimensionsMismatch(ValueError):
    """Exact image-contract mismatch, with only safe numeric diagnostics."""

    def __init__(self, actual: tuple[int, int], expected: tuple[int, int]) -> None:
        super().__init__("image_result_invalid_dimensions")
        self.actual = actual
        self.expected = expected


class ImageResultFormatMismatch(ValueError):
    """Decoded supported image format differs from the provider contract."""

    def __init__(self, actual: str, expected: str) -> None:
        super().__init__("image_result_invalid_format")
        self.actual = actual
        self.expected = expected


def _nano_banana_3_8k(body: dict) -> bool:
    return body.get("model") == "nano-banana-3" and image_resolution(body) == "8K"


def _valid_profile_image_bounds(body: dict, width: int, height: int, *, image_format: str | None = None) -> bool:
    if min(width, height) < 1:
        return False
    if _nano_banana_3_8k(body):
        # ArgoLink's 8K tier can emit a native 10880x6120 JPEG. Keep a
        # decoded-source pixel budget, not an artificial 8192px output cap.
        # Other codecs cannot use libjpeg's scaled validation decode.
        if image_format == "JPEG":
            return width * height <= 70_000_000 and max(width, height) <= 16_384
        return max(width, height) <= 8192
    return width * height <= get_settings().media_image_max_pixels


def image_usage(body: dict, data: dict, *, reference_count: int | None = None) -> dict[str, int]:
    images = data.get("data")
    if not isinstance(images, list) or not images or len(images) > body.get("n", 1):
        raise ValueError("invalid_image_count")
    units = {}
    for item in images:
        # A size mismatch is only actionable after full image verification and
        # decode. Otherwise a truncated JPEG could masquerade as recoverable.
        profile = MODELS.get(body["model"], {}).get("image")
        if profile:
            if not isinstance(item, dict) or not isinstance(item.get("b64_json"), str) or not item["b64_json"]:
                raise ValueError("image_result_missing_bytes")
            maximum = get_settings().media_image_max_bytes
            if len(item["b64_json"]) > 4 * ((maximum + 2) // 3):
                raise ValueError("image_result_too_large")
            content = base64.b64decode(item["b64_json"], validate=True)
            if not content or len(content) > maximum:
                raise ValueError("image_result_too_large")
            dimension_mismatch = None
            format_mismatch = None
            try:
                with Image.open(io.BytesIO(content)) as image:
                    if not _valid_profile_image_bounds(body, image.width, image.height, image_format=image.format):
                        if _nano_banana_3_8k(body):
                            raise ValueError("image_result_too_large")
                        raise ValueError("image_result_invalid_format")
                    expected_format = profile.get("output_format")
                    if expected_format and image.format != expected_format:
                        if image.format not in {"JPEG", "PNG", "WEBP"}:
                            raise ValueError("image_result_invalid_format")
                        format_mismatch = ImageResultFormatMismatch(image.format, expected_format)
                    if profile["frame"] == "size":
                        declared_size = body.get("size", "auto")
                        expected = (
                            tuple(int(side) for side in declared_size.split("x"))
                            if declared_size != "auto"
                            else (profile["max_size_edge"], profile["max_size_edge"])
                        )
                        if (
                            max(image.size) > profile["max_size_edge"]
                            or (declared_size != "auto" and image.size != expected)
                        ):
                            dimension_mismatch = ImageResultDimensionsMismatch(image.size, expected)
                    elif not profile.get("provider_selected_dimensions"):
                        resolution = image_resolution(body).lower()
                        ratio = body.get("aspect_ratio", profile["default_aspect_ratio"])
                        dimensions = next(
                            row["pixels"][resolution] for row in profile["output_sizes"] if row["aspect_ratio"] == ratio
                        )
                        expected = tuple(int(side) for side in dimensions.split("x"))
                        if image.size != expected:
                            dimension_mismatch = ImageResultDimensionsMismatch(image.size, expected)
                    if _nano_banana_3_8k(body) and max(image.size) < 7680:
                        dimension_mismatch = ImageResultDimensionsMismatch(image.size, (7680, 7680))
                    image.verify()
                # verify() checks structure, not pixels. Reopen only after the
                # configured byte/pixel limits and exact dimensions are checked.
                with Image.open(io.BytesIO(content)) as decoded:
                    if _nano_banana_3_8k(body) and decoded.format == "JPEG":
                        # Read the complete JPEG but avoid a full 8K RGB buffer.
                        decoded.draft("RGB", (max(1, decoded.width // 4), max(1, decoded.height // 4)))
                    decoded.load()
            except Image.DecompressionBombError as exc:
                raise ValueError("image_result_too_large") from exc
            if format_mismatch is not None:
                raise format_mismatch
            if dimension_mismatch is not None:
                raise dimension_mismatch
        # GPT charges by actual rendered pixels, never by requested dimensions.
        if body["model"].startswith("gpt-image"):
            encoded = item.get("b64_json")
            if not isinstance(encoded, str):
                raise ValueError("image_dimensions_unavailable")
            with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as img:
                edge = max(img.size)
            tier = "1K" if edge <= 1024 else "2K" if edge <= 2048 else "4K"
        else:
            tier = image_resolution(body)
        units[tier] = units.get(tier, 0) + 1
    if MODELS[body["model"]]["procurement"].get("reference_image_price") is not None:
        count = len(body.get("images", [])) if reference_count is None else reference_count
        if count:
            units["reference_images"] = count
    return units


def recoverable_profile_image_dimensions(body: dict, mismatch: ImageResultDimensionsMismatch) -> bool:
    """Deliver fully verified image output even when the supplier chose a different raster.

    This predicate is called ONLY after image_usage() validated the complete
    encoded file, supported format, decompression, and configured byte/pixel
    bounds, then raised the typed exact-size mismatch. A differing aspect ratio
    or resolution is not a reason to withhold an already generated image.

    The router preserves this response as UNBILLED and schedules reconciliation
    instead of pretending exact-size billable usage was fulfilled.
    """
    profile = MODELS.get(body.get("model"), {}).get("image")
    if not profile or profile.get("frame") not in {"aspect_ratio", "size"}:
        return False
    width, height = mismatch.actual
    return _valid_profile_image_bounds(body, width, height)


def recoverable_profile_image_format(body: dict, mismatch: ImageResultFormatMismatch) -> bool:
    """Allow verified JPEG, PNG or WEBP output with a different declared format.

    The byte and pixel limits, decode and actual image integrity have already
    been checked by image_usage before the typed mismatch can be raised.
    """
    profile = MODELS.get(body.get("model"), {}).get("image")
    return bool(
        profile
        and profile.get("output_format") == mismatch.expected
        and mismatch.actual in {"JPEG", "PNG", "WEBP"}
    )


# Backward-compatible internal name for callers that imported the original
# Seedream-only helper. Do not restore aspect-ratio restrictions.
recoverable_seedream_dimensions = recoverable_profile_image_dimensions


async def inspect_url_images(body: dict, data: dict) -> dict:
    """Read only enough result bytes to identify dimensions, without storing files."""
    from PIL import ImageFile

    from app.infrastructure.public_http import public_http_client

    if MODELS.get(body["model"], {}).get("image"):
        return await _inspect_profile_urls(body, data)
    if not body["model"].startswith("gpt-image"):
        return data
    copied = {**data, "data": [dict(item) for item in data.get("data", [])]}
    async with public_http_client(timeout=20) as client:
        for item in copied["data"]:
            if item.get("b64_json"):
                continue
            if not isinstance(item.get("url"), str):
                raise ValueError("image_dimensions_unavailable")
            parser = ImageFile.Parser()
            header = bytearray()
            async with client.stream("GET", item["url"], headers={"Range": "bytes=0-1048575"}) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes(chunk_size=16384):
                    header.extend(chunk)
                    parser.feed(chunk)
                    if parser.image is not None:
                        # image_usage only reads the header; no pixel decompression.
                        item["b64_json"] = base64.b64encode(header).decode()
                        break
                    if len(header) >= 1048576:
                        raise ValueError("image_dimensions_unavailable")
            if not item.get("b64_json"):
                raise ValueError("image_dimensions_unavailable")
    return copied


async def _inspect_profile_urls(body: dict, data: dict) -> dict:
    """Validate the requested representation, then inspect its bounded bytes."""
    from app.infrastructure.public_http import public_http_client

    items = data.get("data")
    if (
        not isinstance(items, list)
        or not items
        or len(items) > body.get("n", 1)
        or any(not isinstance(item, dict) for item in items)
    ):
        raise ValueError("invalid_image_count")
    requested_format = body.get("response_format", "b64_json")
    if requested_format not in {"b64_json", "url"}:
        raise ValueError("unsupported_response_format")
    if any(not isinstance(item.get(requested_format), str) or not item[requested_format] for item in items):
        raise ValueError("image_result_format_mismatch")
    copied = {**data, "data": [dict(item) for item in items]}
    if requested_format == "b64_json":
        return copied
    maximum = get_settings().media_image_max_bytes
    async with public_http_client(timeout=20) as client:
        for item in copied["data"]:
            # Validate the actual URL delivered to the client, even if the
            # provider also supplies a separate base64 representation.
            content = bytearray()
            async with client.stream("GET", item["url"]) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    if len(content) + len(chunk) > maximum:
                        raise ValueError("image_result_too_large")
                    content.extend(chunk)
            item["b64_json"] = base64.b64encode(content).decode()
    return copied
