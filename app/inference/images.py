import base64
import io
import tempfile
from typing import BinaryIO

from PIL import Image

from app.contracts.registry import MODELS, image_resolution
from app.infrastructure.config import get_settings


class ImageResultDimensionsMismatch(ValueError):
    """Exact image-contract mismatch, with only safe numeric diagnostics."""

    def __init__(self, actual: tuple[int, int], expected: tuple[int, int]) -> None:
        super().__init__("image_result_invalid_dimensions")
        self.actual = actual
        self.expected = expected


def _nano_banana_3_8k(body: dict) -> bool:
    return body.get("model") == "nano-banana-3" and image_resolution(body) == "8K"


def open_generated_raster(content: bytes | BinaryIO) -> Image.Image:
    # Let the installed raster decoders discover the encoding. EPS uses an
    # external PostScript interpreter on load, not an in-process raster decoder.
    Image.init()
    source = io.BytesIO(content) if isinstance(content, bytes) else content
    source.seek(0)
    return Image.open(source, formats=[codec for codec in Image.ID if codec != "EPS"])


def _valid_profile_image_bounds(body: dict, width: int, height: int) -> bool:
    # Do not impose a model-, tier- or aspect-ratio-specific output limit.
    # Only retain the decoder's decompression safety budget (not a file-size policy).
    return min(width, height) >= 1 and width * height <= (Image.MAX_IMAGE_PIXELS or 89_478_485)


def _verified_raster_dimensions(body: dict, source: bytes | BinaryIO) -> tuple[int, int]:
    try:
        with open_generated_raster(source) as image:
            if not _valid_profile_image_bounds(body, image.width, image.height):
                raise ValueError("image_result_too_large")
            dimensions = image.size
            image.verify()
        with open_generated_raster(source) as decoded:
            if _nano_banana_3_8k(body) and decoded.format == "JPEG":
                # Decode the entire JPEG using a reduced working buffer; the
                # original encoded bytes are returned unchanged.
                decoded.draft("RGB", (max(1, decoded.width // 4), max(1, decoded.height // 4)))
            decoded.load()
        return dimensions
    except Image.DecompressionBombError as exc:
        raise ValueError("image_result_too_large") from exc


class _InspectedProfileResponse(dict):
    """Private, locally verified dimensions; never trust a provider JSON field."""

    def __init__(self, data: dict, dimensions: list[tuple[int, int]]) -> None:
        super().__init__(data)
        self.dimensions = dimensions


def image_usage(body: dict, data: dict, *, reference_count: int | None = None) -> dict[str, int]:
    images = data.get("data")
    if not isinstance(images, list) or not images or len(images) > body.get("n", 1):
        raise ValueError("invalid_image_count")
    units = {}
    first_mismatch = None
    for index, item in enumerate(images):
        profile = MODELS.get(body["model"], {}).get("image")
        dimensions = None
        if profile:
            if isinstance(data, _InspectedProfileResponse):
                dimensions = data.dimensions[index]
            else:
                if not isinstance(item, dict) or not isinstance(item.get("b64_json"), str) or not item["b64_json"]:
                    raise ValueError("image_result_missing_bytes")
                content = base64.b64decode(item["b64_json"], validate=True)
                dimensions = _verified_raster_dimensions(body, content)
            width, height = dimensions
            dimension_mismatch = None
            if profile["frame"] == "size":
                declared_size = body.get("size", "auto")
                expected = (
                    tuple(int(side) for side in declared_size.split("x"))
                    if declared_size != "auto"
                    else (profile["max_size_edge"], profile["max_size_edge"])
                )
                if max(dimensions) > profile["max_size_edge"] or (declared_size != "auto" and dimensions != expected):
                    dimension_mismatch = ImageResultDimensionsMismatch(dimensions, expected)
            elif not profile.get("provider_selected_dimensions"):
                resolution = image_resolution(body).lower()
                ratio = body.get("aspect_ratio", profile["default_aspect_ratio"])
                expected = tuple(
                    int(side) for side in next(
                        row["pixels"][resolution] for row in profile["output_sizes"] if row["aspect_ratio"] == ratio
                    ).split("x")
                )
                if dimensions != expected:
                    dimension_mismatch = ImageResultDimensionsMismatch(dimensions, expected)
            if _nano_banana_3_8k(body) and max(width, height) < 7680:
                dimension_mismatch = ImageResultDimensionsMismatch(dimensions, (7680, 7680))
            if dimension_mismatch is not None and first_mismatch is None:
                first_mismatch = dimension_mismatch
        # GPT charges by actual rendered pixels, never by requested dimensions.
        if body["model"].startswith("gpt-image"):
            if dimensions is not None:
                edge = max(dimensions)
            else:
                encoded = item.get("b64_json")
                if not isinstance(encoded, str):
                    raise ValueError("image_dimensions_unavailable")
                with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as img:
                    edge = max(img.size)
            tier = "1K" if edge <= 1024 else "2K" if edge <= 2048 else "4K"
        else:
            tier = image_resolution(body)
        units[tier] = units.get(tier, 0) + 1
    # Do not deliver a mixed batch containing an unchecked/corrupt second image.
    if first_mismatch is not None:
        raise first_mismatch
    if MODELS[body["model"]]["procurement"].get("reference_image_price") is not None:
        count = len(body.get("images", [])) if reference_count is None else reference_count
        if count:
            units["reference_images"] = count
    return units


def recoverable_profile_image_dimensions(body: dict, mismatch: ImageResultDimensionsMismatch) -> bool:
    """Deliver fully verified image output even when the supplier chose a different raster.

    This predicate is called ONLY after image_usage() validated the complete
    encoded file and decoder safety, then raised the typed exact-size mismatch. A differing aspect ratio
    or resolution is not a reason to withhold an already generated image.

    The router preserves this response as UNBILLED and schedules reconciliation
    instead of pretending exact-size billable usage was fulfilled.
    """
    profile = MODELS.get(body.get("model"), {}).get("image")
    if not profile or profile.get("frame") not in {"aspect_ratio", "size"}:
        return False
    width, height = mismatch.actual
    return _valid_profile_image_bounds(body, width, height)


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
    # URL outputs are not base64-encoded into RAM just to inspect them.
    # The existing transport/disk budget is independent of model output policy.
    dimensions = []
    transport_budget = get_settings().media_max_download_bytes
    async with public_http_client(timeout=20) as client:
        for item in copied["data"]:
            with tempfile.SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b") as content:
                async with client.stream("GET", item["url"]) as response:
                    response.raise_for_status()
                    async for chunk in response.aiter_bytes(chunk_size=65536):
                        if content.tell() + len(chunk) > transport_budget:
                            raise ValueError("response_too_large")
                        content.write(chunk)
                dimensions.append(_verified_raster_dimensions(body, content))
    return _InspectedProfileResponse(copied, dimensions)
