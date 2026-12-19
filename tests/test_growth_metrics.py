from datetime import UTC, datetime, timedelta

from app.reporting import growth_metrics

NOW = datetime(2026, 1, 31, tzinfo=UTC)


def test_repeat_windows_require_full_observation_and_exclude_right_boundary():
    rows = []
    for age, delay in [(30, 7), (15, 2), (1, 0), (8, None)]:
        first = NOW - timedelta(days=age)
        rows.append({
            "created_at": first, "first_topup_credited_at": first,
            "repeat_topup_credited_at": None if delay is None else first + timedelta(days=delay),
        })
    result = growth_metrics.summarize(rows, NOW)
    assert result["repeat"]["D7"] == {"eligible": 3, "converted": 1}
    assert result["repeat"]["D30"] == {"eligible": 1, "converted": 1}
    assert result["time_seconds"]["repeat"] == {"n": 3, "median": 172800, "p90": 604800}
    assert result["by_event_date"]["2026-01-08"]["repeat_topup_credited"] == 1
    assert result["counts"]["partner_registered"] == 4


def test_empty_and_out_of_order():
    result = growth_metrics.summarize([], NOW)
    assert result["repeat"]["D7"]["eligible"] == 0
    assert result["time_seconds"]["success"]["median"] is None
    row = {"created_at": NOW - timedelta(days=2), "first_api_success_at": NOW - timedelta(days=3)}
    result = growth_metrics.summarize([row], NOW)
    assert result["invalid_intervals"] == 1
    assert result["counts"]["first_api_success"] == 1
    assert result["time_seconds"]["success"]["n"] == 0
