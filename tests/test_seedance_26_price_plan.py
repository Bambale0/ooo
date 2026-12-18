from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.catalog.seedance_26_pricing import seedance_26_no_reference_plan
from app.contracts.registry import MODELS, OPERATOR_BLOCKLIST


def test_plan_rounds_up_and_publishes_nothing():
    fx = Decimal("83.2852")
    plan = seedance_26_no_reference_plan(fx)
    assert [(row["resolution"], row["amount_rub"]) for row in plan] == [
        ("720p", "27.55"), ("1080p", "67.79"), ("4k", "110.07"),
    ]
    for row in plan:
        retail = Decimal(row["amount_rub"])
        cost = Decimal(row["catalog_cost_usd"]) * fx
        assert (retail - cost) / retail >= Decimal(".35")
        assert row["mode"] == "default"
    assert MODELS["seedance-2.6"]["procurement"]["tiers"] == []
    assert "seedance-2.6" in OPERATOR_BLOCKLIST


@pytest.mark.parametrize("fx", [Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")])
def test_plan_needs_valid_project_fx(fx):
    with pytest.raises(HTTPException):
        seedance_26_no_reference_plan(fx)
