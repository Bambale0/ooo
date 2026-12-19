"""Aggregate one row per partner. Never export partner or source identifiers."""

from collections import Counter, defaultdict
from datetime import UTC, timedelta
from statistics import median

EVENTS = (
    "first_api_key_created", "first_api_success", "first_paid_api_success",
    "first_topup_credited", "repeat_topup_credited",
)


def _aware(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _distribution(values):
    values.sort()
    size = len(values)
    return {
        "n": size, "median": median(values) if size else None,
        "p90": values[(9 * size - 1) // 10] if size else None,
    }


def summarize(rows, as_of):
    counts = dict.fromkeys(("partner_registered", *EVENTS), 0)
    daily = defaultdict(Counter)
    intervals = {"success": [], "topup": [], "repeat": []}
    repeat = {days: {"eligible": 0, "converted": 0} for days in (7, 30)}
    invalid = 0
    for row in rows:
        registered = _aware(row["created_at"])
        events = {"partner_registered": registered}
        for name in EVENTS:
            value = row.get(name + "_at")
            if value is not None:
                events[name] = _aware(value)
        for name, occurred in events.items():
            counts[name] += 1
            daily[occurred.date().isoformat()][name] += 1
        first = events.get("first_topup_credited")
        second = events.get("repeat_topup_credited")
        for key, start, end in (
            ("success", registered, events.get("first_api_success")),
            ("topup", registered, first), ("repeat", first, second),
        ):
            if start is not None and end is not None:
                if end < start:
                    invalid += 1
                else:
                    intervals[key].append((end - start) // timedelta(seconds=1))
        if first is not None:
            for days, window in repeat.items():
                deadline = first + timedelta(days=days)
                if deadline <= as_of:
                    window["eligible"] += 1
                    if second is not None and first <= second < deadline:
                        window["converted"] += 1
    return {
        "counts": counts, "by_event_date": dict(sorted(daily.items())),
        "repeat": {f"D{days}": window for days, window in repeat.items()},
        "time_seconds": {key: _distribution(values) for key, values in intervals.items()},
        "invalid_intervals": invalid,
    }
