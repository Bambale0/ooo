import base64
import io
import unittest
from decimal import Decimal

from PIL import Image

from app.contracts.registry import MODELS, image_reference_limit, validate_request
from app.inference.images import ImageResultDimensionsMismatch, image_usage

MODEL = "nano-banana-3"
RATIOS = ("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "21:9", "1:4", "4:1", "1:8", "8:1")


class NanoBanana3Contract(unittest.TestCase):
    def test_catalog(self):
        self.assertIn(MODEL, MODELS)
        self.assertEqual(
            {t["label"]: t["price"] for t in MODELS[MODEL]["procurement"]["tiers"]},
            {"1K": Decimal(".02"), "2K": Decimal(".02"), "4K": Decimal(".025"), "8K": Decimal(".03")},
        )
        self.assertEqual(image_reference_limit(MODEL, multipart=True), 14)

    def test_documented_controls(self):
        for resolution in ("1k", "2k", "4k", "8k"):
            for ratio in RATIOS:
                for fmt in ("b64_json", "url"):
                    body = {
                        "model": MODEL, "prompt": "Cup", "resolution": resolution,
                        "aspect_ratio": ratio, "n": 4, "response_format": fmt,
                    }
                    with self.subTest(resolution=resolution, ratio=ratio, fmt=fmt):
                        self.assertEqual(validate_request("images/generations", body), body)
                        edited = {**body, "images": [{"image_url": "https://example.org/ref.jpg"}] * 14}
                        self.assertEqual(validate_request("images/edits", edited), edited)
                        self.assertEqual(validate_request("images/edits", body, multipart=True), body)

    def test_invalid_controls(self):
        body = {"model": MODEL, "prompt": "Cup"}
        for controls in ({"size": "4096x4096"}, {"resolution": "16k"}, {"aspect_ratio": "2:1"},
                         {"n": 5}, {"n": True}, {"response_format": "png"}, {"quality": "high"}):
            with self.subTest(controls=controls), self.assertRaises(ValueError):
                validate_request("images/generations", {**body, **controls})
        with self.assertRaises(ValueError):
            validate_request("images/edits", body)
        with self.assertRaises(ValueError):
            validate_request("images/edits", {**body, "images": [{"image_url": "https://example.org/a"}] * 15})

    def test_returned_images_not_requested_count(self):
        buf = io.BytesIO()
        Image.new("RGB", (1024, 1024), "blue").save(buf, format="JPEG")
        result = {"b64_json": base64.b64encode(buf.getvalue()).decode()}
        body = {"model": MODEL, "prompt": "Cup", "resolution": "1k", "n": 4}
        self.assertEqual(image_usage(body, {"data": [result, result]}), {"1K": 2})
        with self.assertRaises(ValueError):
            image_usage(body, {"data": [{"b64_json": "invalid!"}]})

    def test_legacy_nano_url_still_rejected(self):
        with self.assertRaises(ValueError):
            validate_request("images/generations", {
                "model": "nano-banana-2.1", "prompt": "Cup", "response_format": "url",
            })

    def test_8k_requires_a_valid_8k_raster_without_expanding_lower_tier_limits(self):
        body = {"model": MODEL, "prompt": "Cup", "resolution": "8k"}

        def jpeg(width, height):
            buf = io.BytesIO()
            Image.new("L", (width, height), 32).save(buf, format="JPEG")
            return {"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}]}

        square_8k = jpeg(8192, 8192)
        self.assertEqual(image_usage(body, square_8k), {"8K": 1})
        with self.assertRaisesRegex(ValueError, "image_result_invalid_format"):
            image_usage({**body, "resolution": "4k"}, square_8k)
        with self.assertRaises(ImageResultDimensionsMismatch):
            image_usage(body, jpeg(4096, 1024))
        self.assertEqual(image_usage({**body, "aspect_ratio": "16:9"}, jpeg(10880, 6120)), {"8K": 1})
        with self.assertRaisesRegex(ValueError, "image_result_too_large"):
            image_usage(body, jpeg(16385, 512))

    def test_price_plan_uses_gross_margin_and_rounds_up(self):
        from app.catalog.nano_banana_3 import eight_k_price, price_plan

        rows = price_plan(Decimal("85"), Decimal("0.30"))
        self.assertEqual(
            [p.price_rub for p in rows], [Decimal("2.43"), Decimal("2.43"), Decimal("3.04"), Decimal("4.00")],
        )
        for row in rows:
            self.assertGreaterEqual(
                (row.price_rub - row.provider_cost_usdt * Decimal("85")) / row.price_rub, Decimal(".30"),
            )
        with self.assertRaisesRegex(ValueError, "reviewed_8k_price_below_margin"):
            eight_k_price(Decimal("94"), Decimal(".30"))

    def test_model_docs_cover_both_endpoints(self):
        from app.api.model_integration import model_document

        doc = model_document(MODEL, "Nano Banana 3", "https://example.org")
        self.assertEqual({protocol for protocol, _ in doc.examples}, {"images/generations", "images/edits"})


    def test_live_contract_rejects_missing_or_changed_limits(self):
        from copy import deepcopy

        from app.catalog.nano_banana_3 import check_live_contract

        entry = MODELS[MODEL]
        live = {
            "id": MODEL,
            "category": entry["category"],
            "endpoint": entry["endpoint"],
            "pricing": {"effective": deepcopy(entry["procurement"])},
            "image": {k: deepcopy(v) for k, v in entry["image"].items() if k not in {
                "request_fields", "output_format", "provider_selected_dimensions",
            }},
        }
        check_live_contract(live)
        missing = deepcopy(live)
        del missing["image"]["max_references"]
        with self.assertRaisesRegex(ValueError, "provider_contract_drift"):
            check_live_contract(missing)
        changed = deepcopy(live)
        changed["pricing"]["effective"]["tiers"][0]["price"] = Decimal(".03")
        with self.assertRaisesRegex(ValueError, "provider_contract_drift"):
            check_live_contract(changed)
