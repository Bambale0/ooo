# Партнёрская программа

## Правила

- Сумму зачисления на API-баланс выбирает сам приглашённый пользователь. Для
  Lava.top checkout по умолчанию равен введённой сумме (`LAVA_TOP_SURCHARGE_RATE=0`).
- 7% начисляется от подтверждённой суммы, зачисленной на API-баланс, без учёта
  возможной исторической надбавки Lava.top.
- 20% от полной цены заказа на разработку начисляется один раз — только после
  подтверждённой оплаты и аванса 30%, и остатка 70%.
- Атрибуция первого валидного перехода бессрочная и не заменяется другой ссылкой.
- Саморефералы не атрибутируются.
- Начисление создаётся только после серверной проверки платежа у провайдера.

Партнёр видит ссылку, число приглашённых и чистую сумму начислений в Telegram-разделе
«Партнёрская программа». Суммы хранятся отдельным append-only ledger и не смешиваются
с API-балансом. Автоматический вывод вознаграждений в этот релиз не входит: способ и
реквизиты выплаты требуют отдельного подтверждённого бизнес-процесса.

## Идемпотентность и возвраты

Для каждого API-пополнения или полностью оплаченного проекта используется уникальный
ключ денежного события. Повторная доставка webhook возвращает прежний результат. При
подтверждённом частичном или полном возврате API-пополнения создаётся компенсирующая
реферальная запись, рассчитанная от исходной ставки 7%; старые записи не изменяются.

## Настройка

- `TELEGRAM_BOT_USERNAME` — username для готовой реферальной ссылки.
- существующие `LAVA_TOP_API_KEY`, `LAVA_TOP_OFFER_ID` и
  `LAVA_TOP_WEBHOOK_SECRET` используются для создания и подтверждения как
  API-пополнений, так и отдельных счетов по разработке.

## Web referrals (GROWTH-03, off by default)

`WEB_REFERRAL_CONTEXT_ENABLED=false` leaves the existing flow untouched. With
the flag on, the API origin accepts `/r/<existing-code>`. A valid code belonging
to an active partner is stored server-side for 24 hours; the browser receives
an opaque, secure first-party cookie. Existing valid browser context is retained
without extending its lifetime. All redirects are to the same-origin cabinet;
invalid codes set no cookie. If storage is unavailable, the invite entry
returns a retryable 503 instead of implying it was saved.

With both this flag and `WEB_REFERRAL_ACTIVATION_ENABLED=true`, cabinet users
also receive the web link and new Yandex registrations freeze the invitation
decision in the consent and activation transaction. Direct sign-ups without
a valid invite freeze a no-referrer decision. GitHub signup is not part of
this rollout slice. No historical records or balances are backfilled.

Before enabling production: apply and verify the additive schema, review the
privacy notice for the first-party cookie, test both client journeys and credit/
refund reconciliation in staging, and separately confirm frontend rollout.
Concurrent first visits without a prior browser cookie are not a durable
first-touch claim; the first successful signup transaction owns that decision.
Rollback: disable activation and invitation flags; leave existing decisions and
ledger entries intact.
