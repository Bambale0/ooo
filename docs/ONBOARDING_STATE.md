# Единый onboarding: контракт состояния v1 (#340)

Существующие веб- и Telegram-потоки входа, согласия, заявки и выдачи ключей
не изменены. Хранилище Partner ещё не содержало необязательный общий
статус onboarding. Новый сервис не добавляет экран, кнопку или команду;
подключение web и Telegram остаётся задачей #341, события — #342.

Trusted caller передаёт канонический Partner.id из существующего входа, а не
параметр из формы или callback. Модель команды не принимает user/partner ID.
Видимость ограничена активными неадминистративными аккаунтами с
created_at не раньше явного UTC-среза. Отключение даёт тот же результат,
что недоступный аккаунт. Старых партнёров не перепроходим и не заполняем
их историю. Присутствие состояния не заменяет проверку eligibility.

- Версия контракта 1; revision 0 означает состояние без сохранённого выбора.
- Intent: existing_project, migration, new_service, partnership, development.
- select_intent явно активирует или меняет выбор; skip сохраняет выбор,
  resume возвращает его или not_started. Чтение и no-op не создают строку.
- Compare-and-set по revision; повтор уже применённого изменения не повышает
  revision, несогласованное новое изменение проигрывает с конфликтом.
  Транспорт перечитывает текущий снимок при конфликте, не повторяет запись
  автоматически с новым токеном. Сервис не делает commit за вызывающий код.
- Новая запись одна на Partner.id, без токенов, секретов и дублей аккаунта.
  Удаление партнёра удаляет только его состояние onboarding штатным FK.
- Факты первого ключа, зачисления, API-успеха и оплаченного успеха считаются
  при чтении из тех же доказательных наборов GROWTH-01, что и #312. Шаги
  независимы: допустимо пополнить баланс раньше первого запроса. Отзыв
  ключа не стирает факт его создания. Переключение выбора или пропуск
  не создаёт событий, ключей, оплаченных запросов или зачёта несуществующих
  действий. Просмотр документации и выбор модели отдельно не утверждаются.
- Выбор «партнёрство» или «заказ разработки» — только intent, не заявка,
  не согласие на рассылку, не выставление счёта.

## Выкладка

По умолчанию ONBOARDING_ENABLED=false; ONBOARDING_COHORT_FROM без явного
значения не допускает никого, значение должно быть timezone-aware.
Сначала независимый approved backup/restore и штатная миграция, затем
приложение с флагом off. Порядок обновления с текущей боевой версии —
`20261220_telegram_locale` → `20261220_acquisition_first_touch` (#307) →
`20261221_partner_onboarding`. До обновления проверить одну вершину
через `alembic heads`, после — `alembic current --check-heads` и `alembic check`.
Если тестовая база уже на старой ветке онбординга без таблицы атрибуции,
не выполнять stamp. Создать чистый стенд или отдельно согласовать восстановление.
Включение после #341 и проверки канонической identity на контролируемых
аккаунтах. Откат поведения выключением флага и перезапуском; при
сохранённых выборах downgrade запрещён, чтобы не потерять данные.

## Cross-surface navigation (#341)

Both interfaces call the same service for a trusted Partner authenticated via
the existing cabinet cookie or private Telegram update. Links carry only
one-time opaque navigation context, not login credentials, keys, IDs, money,
or a caller-selected return URL. Redis expiry is five minutes; a foreign actor
cannot consume the link, and replay cannot navigate to someone else's state.
Ordinary links to models, API keys, docs, credits and activity only open
existing screens. They never generate a key, charge, accept documents or
complete a milestone by clicking.

The web-to-bot link requires the already linked Telegram account. Unlinked
users can keep using the web flow; this change does not add a linking or
registration path. Bot-to-web context is carried in the URL fragment and
posted with the existing session CSRF only after authentication. If the
browser is signed out, the existing Telegram sign-in is used (no link-driven
session and no registration path); a wrong account must use its normal
logout and sign in with the linked Telegram identity. Missing, expired,
denied, or already-consumed context does not modify any state. EN/RU uses
the existing cabinet locale and bot English flag; no profile preferences are
overwritten. Browser fragment is removed before the POST and never sent to
logging by URL. Browser/TG preflight uses HTTPS and fixed owned destinations.

Release depends on #340 migration and approved independent restore, with
onboarding off by default. No extra migration for #341. Keep disabled until
owner-authorized end-to-end verification on real Telegram/Safari; mock login
and browser mobile viewport do not establish device compatibility.
