# Telegram cabinet language preview

`TELEGRAM_ENGLISH_ENABLED=false` is the release default. With the flag on,
updates from an English Telegram client (`en`, including regional variants)
select English for the user-facing cabinet. Russian and unknown locales keep
the existing Russian flow. The configured administrator always sees Russian.
Selection is scoped to each update and the normalized language is stored on the Telegram dialog. It is not read from message text or stored in payments or callback data.

Translations use keyed Russian and English catalogs, with matching
placeholders verified by tests. User-entered content, model IDs, URLs,
authorization, consent versions, currencies, and billing logic are unchanged.

This is a user-facing preview: onboarding, menus, API keys, invoices, history,
support, development requests and invoice screens, trial entry, referrals, and
model-document navigation are covered.
Published legal and model PDF content stays in Russian. Registration outcomes,
support replies/closure, top-up credit, referral events, and development status/invoice notices use the recipient’s
saved Telegram language, defaulting to Russian for missing language, disabled
flag, and administrators. Queued notifications keep their original wording.
Telegram staging verification remains a launch check. Do not enable the flag in production without that review. The schema
addition must be deployed before enabling; disabling the flag prevents creating
new English notifications.
