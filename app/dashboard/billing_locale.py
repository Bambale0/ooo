"""Payment presentation labels; never parse, convert or rewrite payment values."""

from app.payments.methods import LABELS

_EN_METHODS = {
    "lava_top": "SBP · Lava.top",
    "lava_card": "Russian cards · Visa / Mastercard / MIR",
    "lava_visa": "International cards · Visa / Mastercard (USD)",
    "lava_paypal": "PayPal · international cards (USD)",
    "crypto_pay": "Crypto Bot · USDT / TON",
}

EN_STATUS = {
    "active": "Awaiting payment",
    "creating": "Creating",
    "paid": "Paid",
    "paid_waiting_credit": "Awaiting credit",
    "credited": "Credited",
    "expired": "Expired",
    "refunded": "Refunded",
    "partially_refunded": "Partially refunded",
    "cancelled": "Cancelled",
    "creation_unknown": "Pending confirmation",
}


def payment_method_label(method: str, language: str, fallback: str = "") -> str:
    return (_EN_METHODS if language == "en" else LABELS).get(method, LABELS.get(method, fallback or method))
