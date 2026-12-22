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

The web program starts disabled. The operator can enable or disable it from
Cabinet → Веб-рефералы · админ. The PostgreSQL setting takes effect without a restart;
only the configured administrator can change it. With the switch on, the API origin accepts `/r/<existing-code>`. A valid code belonging
to an active partner is stored server-side for 24 hours; the browser receives
an opaque, secure first-party cookie. Invited users see its purpose, lifetime,
and commission implications before signup. Existing valid browser context is retained
without extending its lifetime. All redirects are to the same-origin cabinet;
invalid codes set no cookie. If storage is unavailable, the invite entry
returns a retryable 503 instead of implying it was saved.

When enabled, cabinet users also receive the web link and new Yandex registrations freeze the invitation
decision in the consent and activation transaction. Direct sign-ups without
a valid invite freeze a no-referrer decision. GitHub signup is not part of
this rollout slice. No historical records or balances are backfilled.

### Release checklist

1. On a PostgreSQL copy with synthetic or authorized scrubbed data, migrate to
   `20261220_web_referral_identity` and run `alembic check`. Preserve existing
   Telegram decisions and commission records and verify that an old client
   can continue generating entries with Telegram IDs only. Do not backfill.
2. On the exact staging build and API hostname, verify the disabled path,
   then turn on the admin switch on staging only. Use two different
   existing invitation codes in one browser: the second must neither replace
   the first nor renew its 24-hour lifetime. Test a new Yandex signup with
   consent and an existing account sign-in, in Safari on a physical iPhone
   as well as a desktop browser. Verify that only the new account is
   attributed and that Telegram deep links remain unchanged.
3. Reconcile staging fixtures for ₽1,000 credited exactly once and two
   confirmed refunds (₽333.33 + ₽666.67): referral ledger must show a
   ₽70 credit and exact net ₽0, even when confirmations are replayed.
   Confirm no reversal is created for a payment with no original commission.
4. Review the published privacy notice for the first-party cookie and the
   retained attribution. Check frontend/API version parity and the public
   redirect before enabling production. Confirm service health, schema
   revision and a recoverable backup first.

Concurrent first visits without a prior browser cookie are not a durable
first-touch claim; the first successful signup transaction owns that decision.
Rollback: switch off web referrals in the cabinet. This stops new captures and claims,
without changing existing decisions, their commissions or Telegram referrals. The migration deliberately refuses a downgrade once
web-only rows exist.

## Оценка и проверка вознаграждений

На /partners и /partners?lang=en калькулятор принимает один пример зачисления
и один полностью оплаченный заказ. Округление каждого события совпадает с
commission_amount. Сервер не сохраняет пример и не создаёт проводок.
Раздел referrals кабинета фильтрует историю по виду операции. Итоги за всё
время учитывают только существующие комиссии владельца. Возвраты показаны
отдельно, балансовая сумма уже учитывает их знак. Неподтверждённые операции
не считаются ожидаемой выплатой. Текст приглашения копируется по кнопке,
автоматической отправки нет. При выключенной веб-привязке остаётся ссылка бота.
