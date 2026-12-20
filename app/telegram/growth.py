"""Owner-only growth report; same projection as the protected reporting API."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.infrastructure.config import get_settings
from app.reporting.growth import growth_economics, growth_funding, growth_funnel
from app.telegram.ui import format_msk, keyboard, show


def _rate(numerator: int, denominator: int) -> str:
    if not denominator:
        return "—"
    return f"{Decimal(numerator) * 100 / Decimal(denominator):.1f}%"


async def show_growth(event, db, days: int) -> None:
    now = datetime.now(UTC)
    start = now - timedelta(days=days)
    report = await growth_funnel(db, start, now, now)
    funding = await growth_funding(db, start, now)
    usage = await growth_economics(db, start, now)
    margin = "нет полных данных"
    if usage["margin_usdt"] is not None:
        margin = f"{usage['margin_usdt']} USDT ({usage['margin_percent']}%)"
    amounts, operations = funding["amounts_rub"], funding["counts"]
    c, cash, gaps = report["counts"], report["cash"], report["data_quality"]
    activation = report["activation"]
    registered = c["partner_registered"]
    paying = c["first_topup_credited"]
    repeated = c["repeat_topup_credited"]
    lines = [
        f"Воронка API — {days} дн.",
        f"Когорта: {format_msk(start)} — {format_msk(now)}",
        "Только новые партнёры этого периода; события до текущего момента.",
        "",
        f"Регистрации: {registered}",
        f"Первый API-ключ: {c['first_api_key_created']}",
        f"Первый успешный API-запрос: {c['first_api_success']} ({_rate(c['first_api_success'], registered)})",
        f"Первый оплаченный API-запрос: {c['first_paid_api_success']}",
        f"Первое пополнение: {paying} ({_rate(paying, registered)})",
        f"Повторное пополнение: {repeated} ({_rate(repeated, paying)} от платящих)",
        f"Всего подтверждённых пополнений: {c['topup_credited']}",
        "",
        "Партнёры с API-ключом",
        f"Нет записанных попыток: {activation['no_recorded_attempt']}",
        f"Попытка без подтверждённого успеха: {activation['attempt_without_success']}",
        f"Завершение без доказательств: {activation['unverified_completion']}",
        f"Подтверждённый успех: {activation['verified_success']}",
        "",
        "Новые партнёры · подтверждённые счета",
        f"Пополнения: {cash['gross_credited_rub']} ₽",
        f"Возвраты: {cash['refunds_rub']} ₽",
        f"Чистые пополнения: {cash['net_credited_rub']} ₽",
        "Это движение средств на баланс, не выручка от расходования API.",
        "",
        f"Все партнёры за {days} дн. · по дате операции",
        f"Crypto Pay: {amounts['crypto_pay']} ₽ ({operations['crypto_pay']})",
        f"Lava: {amounts['lava_top']} ₽ ({operations['lava_top']})",
        f"Ручные начисления: {amounts['manual_credit']} ₽ ({operations['manual_credit']})",
        f"Из них оплаты, отмеченные админом: {amounts['manual_declared_payment']} ₽",
        f"Первая оплата с учётом отмеченных: {operations['first_including_declared']}",
        f"Вторая оплата с учётом отмеченных: {operations['repeat_including_declared']}",
        f"Ручные по всем пометкам: карта {amounts['manual_card']} ₽, крипта {amounts['manual_crypto']} ₽",
        f"Без классификации: {amounts['manual_unknown']} ₽",
        f"Всего зачислено: {amounts['gross_credits']} ₽",
        f"Ручные списания: {amounts['manual_debit']} ₽",
        f"Возвраты по счетам: {amounts['provider_refund']} ₽",
        f"Итого после списаний и возвратов: {amounts['net_funding']} ₽",
        f"Оценка оплат до возвратов по счетам и пометкам: {amounts['estimated_payments']} ₽",
        "",
        f"Подтверждённый расход API: {usage['settled_rub']} ₽ ({usage['settled']} запросов)",
        f"Валовая маржа API: {margin}",
        f"Без сверки: {usage['unverified']}, без курса или закупки: {usage['missing_snapshots']}",
        "",
        "Исторические записи когорты без доказательства:",
        f"завершения: {gaps['completed_generations_without_timestamp']}, "
        f"пополнения: {gaps['credited_invoices_without_evidence']}, возвраты: {gaps['refunds_without_evidence']}",
    ]
    settings = get_settings()
    sales = [("Продажи", settings.public_api_base_url.rstrip("/") + f"/cabinet/admin/sales?days={days}")]
    if not settings.founder_sales_enabled:
        sales = []
    await show(event, "\n".join(lines), keyboard(
        ("7 дней", "admin_growth:7"), ("30 дней", "admin_growth:30"),
        *sales, back="admin_menu",
    ))
