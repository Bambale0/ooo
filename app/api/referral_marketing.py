"""Public partner program; rates are shared with the referral ledger."""

from decimal import Decimal

from app.api.public_ui import page
from app.referrals.service import API_TOPUP_RATE, DEVELOPMENT_ORDER_RATE, commission_amount, rate_percent


def referral_marketing_page(*, web_enabled: bool = False, lang="ru", values=None):
    api_rate = rate_percent(API_TOPUP_RATE)
    development_rate = rate_percent(DEVELOPMENT_ORDER_RATE)
    calculator = _estimate_form(lang, values)
    if lang == "en":
        where = "your first valid web invitation at signup or Telegram" if web_enabled else "Telegram"
        return page(
            "Neuronych API referral program", (
                '<section class="marketing-section"><h2>Refer clients</h2>'
                f'<p>Earn {api_rate} on each confirmed API deposit and {development_rate} on fully paid '
                'development projects. An advance alone does not qualify. Refunds may reduce earnings.</p>'
                f'<p>Open your account and share your link with interested clients via {where}. '
                'The first binding is permanent. Self-referrals do not qualify.</p>'
                '<p>Rewards are separate from API credit. Contact support about payouts.</p></section>'
                + calculator + '<a class="button primary" href="/cabinet?section=referrals&amp;lang=en">'
                'My referrals →</a>'
            ), lang, partners=True,
        )
    sharing = (
        "Веб-ссылка ведёт в кабинет и не требует Telegram. Ссылка для Telegram также доступна."
        if web_enabled else "Она ведёт в Telegram-бота."
    )
    attribution = (
        "В веб-кабинете привязка происходит после регистрации по действительной ссылке. "
        "В Telegram учитывается первое посещение бота."
        if web_enabled else "При первом посещении Telegram-бота по действительной партнёрской ссылке."
    )
    body = (
        '<section class="marketing-section" aria-labelledby="rewards">'
        '<p class="eyebrow">01 / Вознаграждение</p><h2 id="rewards">Два направления сотрудничества</h2>'
        '<p>Рекомендуйте те решения, которые подходят вашей аудитории.</p>'
        '<div class="capability-grid referral-reward-grid">'
        '<article class="capability-card"><span class="card-number">API · ПОЖИЗНЕННО</span>'
        f'<strong class="referral-rate">{api_rate}</strong><h3>От пополнений API</h3>'
        '<p>Вознаграждение начисляется с каждого подтверждённого пополнения API привлечённого клиента. '
        'Повторные пополнения также учитываются.</p></article>'
        '<article class="capability-card"><span class="card-number">РАЗРАБОТКА · ЗА ЗАКАЗ</span>'
        f'<strong class="referral-rate">{development_rate}</strong><h3>От заказов на разработку</h3>'
        '<p>Получайте вознаграждение за приведённого заказчика после полной оплаты заказа '
        'на разработку.</p></article></div></section>'
        f'{calculator}'
        '<section class="marketing-section" aria-labelledby="how">'
        '<p class="eyebrow">02 / Как это работает</p><h2 id="how">От рекомендации до начисления</h2>'
        '<ol class="onboarding-steps">'
        '<li><h3>Получите ссылку</h3><p>Войдите в личный кабинет и откройте раздел '
        '«Партнёрская программа».</p></li>'
        '<li><h3>Приглашайте клиентов</h3><p>Поделитесь персональной ссылкой с клиентами '
        f'и вашей аудиторией. {sharing}</p></li>'
        '<li><h3>Следите за результатом</h3><p>Смотрите количество приглашений и историю '
        'начислений в веб-кабинете.</p></li></ol></section>'
        '<section class="marketing-section" aria-labelledby="audience">'
        '<p class="eyebrow">03 / Для кого</p><h2 id="audience">Создавайте ценность вместе с нами</h2>'
        '<div class="capability-grid">'
        '<article class="capability-card"><h3>Разработчикам</h3>'
        '<p>Рекомендуйте API командам, которые создают ботов, приложения и AI-сервисы.</p></article>'
        '<article class="capability-card"><h3>Агентствам и интеграторам</h3>'
        '<p>Предлагайте решения для автоматизации, AI-интеграции и разработки вашим клиентам.</p></article>'
        '<article class="capability-card"><h3>Авторам и сообществам</h3>'
        '<p>Рассказывайте о платформе аудитории, которая интересуется нейросетями и технологиями.</p></article>'
        '</div></section>'
        '<section class="marketing-section" aria-labelledby="faq">'
        '<p class="eyebrow">04 / Условия</p><h2 id="faq">Частые вопросы</h2>'
        '<div class="referral-faq">'
        f'<details><summary>Как закрепляется реферал?</summary><p>{attribution} '
        'В дальнейшем привязка не меняется. '
        'Самоприглашения и повторная привязка не учитываются.</p></details>'
        '<details><summary>Когда начисляется вознаграждение?</summary>'
        '<p>По API — после подтверждённого пополнения. По разработке — после полной оплаты заказа. '
        'Возвраты могут корректировать ранее начисленные суммы.</p></details>'
        '<details><summary>Как посмотреть статистику?</summary>'
        '<p>Откройте раздел «Партнёрская программа» в веб-кабинете. Там доступны ваша ссылка, '
        'количество приглашений и история начислений в рублях.</p></details>'
        '<details><summary>Как получить вознаграждение?</summary>'
        '<p>Начисления отображаются отдельно от API-баланса. По вопросу получения '
        'вознаграждения обратитесь в Telegram-поддержку.</p></details>'
        '</div></section>'
        '<section class="marketing-cta"><div><p class="eyebrow">Начните сотрудничество</p>'
        '<h2>Ваша первая рекомендация начинается со ссылки</h2>'
        '<p>Войдите в действующий аккаунт, получите персональную ссылку и поделитесь ею.</p></div>'
        '<a class="button primary" href="/cabinet?section=referrals">В партнёрский кабинет →</a></section>'
    )
    return page(
        "Партнёрская программа Нейроныч API — реферальные вознаграждения",
        body,
        partners=True,
        seo_description=(
            f"Партнёрская программа Нейроныч: {api_rate} от пополнений API пожизненно "
            f"и {development_rate} от полностью оплаченных заказов на разработку. Личный кабинет партнёра."
        ),
    )


def _estimate_form(lang, values):
    def t(ru, en):
        return ru if lang == "ru" else en

    topup, order = values or (Decimal(0), Decimal(0))
    result = ""
    if values:
        api = commission_amount(topup, API_TOPUP_RATE) if topup else Decimal("0.00")
        dev = commission_amount(order, DEVELOPMENT_ORDER_RATE) if order else Decimal("0.00")
        result = (
            f'<p>API · {api} ₽ + {t("Разработка", "Development")} · {dev} ₽</p>'
            f'<output id="reward-total">{api + dev} ₽</output>'
        )
    return (
        '<section class="marketing-section" id="estimate">'
        f'<h2>{t("Оценка вознаграждения", "Estimate your reward")}</h2>'
        f'<p>{t("Пример для одного пополнения и одного заказа. Фактические начисления зависят от оплат и возвратов.",
                "One deposit and one order. Actual rewards depend on payments and refunds.")}</p>'
        '<form method="post" action="/partners/estimate#estimate">'
        f'<input type="hidden" name="lang" value="{lang}">'
        f'<p><label>{t("Подтверждённое пополнение API", "Confirmed API deposit")} ₽ '
        f'<input type="number" step="0.01" min="0" max="9999999999.99" required name="topup" value="{topup}">'
        f'</label></p><p><label>{t("Полностью оплаченный проект", "Fully paid project")} ₽ '
        f'<input type="number" step="0.01" min="0" max="9999999999.99" required name="order" value="{order}">'
        f'</label></p><button class="button primary">{t("Рассчитать", "Calculate")}</button>'
        f'{result}</form></section>'
    )
