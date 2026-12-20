"""Stable manual credit labels. Treat v1 values as immutable ledger data."""

PURPOSES = {
    "card": "Оплата картой",
    "crypto": "Оплата криптовалютой",
    "cash": "Оплата наличными",
    "bonus": "Бонус",
    "test": "Тест",
    "debt": "В долг",
    "refund": "Возврат",
}
PREFIX = "[funding:"
NOTES = {key: f"[funding:v1:{key}] {label}" for key, label in PURPOSES.items()}
BY_NOTE = {note: key for key, note in NOTES.items()}
PAYMENT_NOTES = tuple(NOTES[key] for key in ("card", "crypto", "cash"))
