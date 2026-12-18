import pytest

from app.catalog.seedance_26_pricing import seedance_26_usage

BASE = {"output_seconds": 5, "reference_video_seconds": 3, "billed_seconds": 8}


@pytest.mark.parametrize(("usage", "has_input", "expected"), [
    ({**BASE, "billed_seconds_exact": "9.00"}, True, "9"),
    ({"output_seconds": 5, "reference_video_seconds": 7, "billed_seconds": 12,
      "billed_seconds_exact": "11.50"}, True, "11.5"),
    ({"output_seconds": 5, "reference_video_seconds": 0, "billed_seconds": 5}, False, "5"),
])
def test_use_receipt_not_legacy_whole_seconds(usage, has_input, expected):
    assert seedance_26_usage(usage, reserved=35, output_seconds=5, has_video_input=has_input) == expected


@pytest.mark.parametrize("changes", [
    {"billed_seconds_exact": "8.99"}, {"billed_seconds_exact": "35.01"},
    {"billed_seconds_exact": None}, {"billed_seconds_exact": "9.001"},
    {"output_seconds": 6}, {"reference_video_seconds": True}, {"billed_seconds": 7},
])
def test_bad_receipt_requires_reconciliation(changes):
    with pytest.raises(ValueError, match="invalid_seedance_26_usage"):
        seedance_26_usage({**BASE, "billed_seconds_exact": "9", **changes},
                          reserved=35, output_seconds=5, has_video_input=True)
