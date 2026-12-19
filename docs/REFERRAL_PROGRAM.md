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

## Web invite preview (GROWTH-03, off by default)

`WEB_REFERRAL_CONTEXT_ENABLED=false` leaves the existing flow untouched. With
the flag on, the API origin accepts `/r/<existing-code>`. A valid code belonging
to an active partner is stored server-side for 24 hours; the browser receives
an opaque, secure first-party cookie. Existing valid browser context is retained
without extending its lifetime. All redirects are to the same-origin cabinet;
invalid codes set no cookie. If storage is unavailable, the invite entry
returns a retryable 503 instead of implying it was saved.

This step does not claim an invitation at signup or create any commission. Do
not publish the link or enable the flag in production until signup carries the
context into authenticated consent/activation, canonical partner attribution is
transactional, payout and refund tests pass, and the privacy notice covers the
cookie. Concurrent first visits without a browser cookie are not a durable
first-touch claim; the later registration transaction owns that decision.
