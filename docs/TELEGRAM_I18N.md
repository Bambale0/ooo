# Telegram cabinet language preview

`TELEGRAM_ENGLISH_ENABLED=false` is the release default. With the flag on,
updates from an English Telegram client (`en`, including regional variants)
select English for the user-facing cabinet. Russian and unknown locales keep
the existing Russian flow. The configured administrator always sees Russian.
Selection is scoped to the current update; it is not read from message text
or stored in payments, account records, or callback data.

Translations use keyed Russian and English catalogs, with matching
placeholders verified by tests. User-entered content, model IDs, URLs,
authorization, consent versions, currencies, and billing logic are unchanged.

This is a user-facing preview: onboarding, menus, API keys, invoices, history,
support, development requests and invoice screens, trial entry, referrals, and
model-document navigation are covered.
Published legal and model PDF content stays in Russian. Notifications rendered
outside an inbound Telegram update stay in Russian: recipient locale is not
persisted and taking the triggering user’s locale could select the wrong one.
Asynchronous copy and residual edge cases still need localization/audit.
Do not enable the flag in production without that review and actual Telegram
staging verification. Rollback is setting the flag off; no migration is needed.
