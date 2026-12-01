"""Public checkout choices, independent of the persisted settlement provider."""

from app.infrastructure.config import get_settings

LABELS = {
    "lava_top": "СБП · Lava.top",
    "lava_card": "Карты РФ · Visa / Mastercard / МИР",
    "lava_visa": "Зарубежные карты · Visa / Mastercard (USD)",
    "lava_paypal": "PayPal · зарубежные карты (USD)",
    "crypto_pay": "Крипто Бот · USDT / TON",
}
LAVA_ASSETS = {
    "lava_top": "RUB:SBP",
    "lava_card": "RUB:CARD",
    "lava_visa": "USD:CARD",
    "lava_paypal": "USD:PAYPAL",
}
LAVA_ROUTES = {
    "lava_top": ("RUB", "PAY2ME", "SBP"),
    "lava_card": ("RUB", "SMART_GLOCAL", "CARD"),
    "lava_visa": ("USD", "UNLIMIT", "CARD"),
    "lava_paypal": ("USD", "PAYPAL", None),
}
USD_METHODS = frozenset({"lava_visa", "lava_paypal"})


def available_methods() -> tuple[str, ...]:
    settings = get_settings()
    methods = []
    if settings.lava_top_api_key and settings.lava_top_offer_id and settings.lava_top_webhook_secret:
        methods.append("lava_top")
        for method, enabled in (
            ("lava_card", settings.lava_top_card_enabled),
            ("lava_visa", settings.lava_top_visa_enabled),
            ("lava_paypal", settings.lava_top_paypal_enabled),
        ):
            if enabled:
                methods.append(method)
    if settings.crypto_pay_api_token:
        methods.append("crypto_pay")
    return tuple(methods)


def invoice_method(payment) -> str:
    if payment.provider != "lava_top":
        return payment.provider
    return next((m for m, assets in LAVA_ASSETS.items() if assets == payment.accepted_assets), "lava_top")


def checkout_label(payment) -> str:
    currency = payment.checkout_currency
    if currency == "USD":
        return f"${payment.checkout_amount:,.2f} USD"
    return f"{payment.checkout_amount:,.2f} ₽"
