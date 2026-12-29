# Consented acquisition first touch (#261)

This slice is disabled unless `ACQUISITION_ENABLED=true`. No JavaScript pixels, external exports or campaign-spend reporting.

Build an optional landing URL `/a?utm_source=directory&utm_medium=cpc&utm_campaign=api-launch`. Labels are short public ASCII slugs, never names, email, URLs, click IDs or other personal data. Only those three fields are stored and only after explicit consent via the same-origin form. Declining opens the cabinet without storing a new context. Direct links and ordinary UTM links retain their prior behavior. The optional landing is noindex. No referral rewards or referral history change.

A consented first touch stays in a separate Redis record for up to 30 days behind an opaque cookie, not renewed on repeat visits. Web signup carries it across existing same-origin pages and OAuth redirects. The optional Telegram choice creates a 15-minute one-time start token carrying the same source; replay fails and later tokens never replace a still-valid first touch for that Telegram identity. Forwarding a token shares its source, not a login or referral. Missing/expired/declined contexts remain unattributed; do not infer direct traffic.

At successful new Yandex, GitHub or Telegram self-service activation, after terms/privacy consent, PostgreSQL records one immutable snapshot per newly created Partner. Existing account login/link, approval of unrelated admin applications, failed signup and prior historical data are unchanged. Redis disruption does not block onboarding. No payment, balance or funnel records are touched. Before enabling, apply Alembic and verify the host proxy matches the bundled exact /a rule (no access logs there), and any additional edge/proxy does not retain landing query strings. Then verify optional consent, Yandex/GitHub callback, Telegram handoff after fresh consent, and tenant/privacy review. Disable the flag and restart to roll back behavior without erasing snapshots.

### Production go/no-go

- Keep `ACQUISITION_ENABLED=false`. Confirm the production schema parent and
  candidate commit before any migration.
- Before applying the schema, use the approved independent backup location
  and a production-data-approved isolated PostgreSQL target in the permitted
  region. Retrieve the encrypted backup and checksum from that location,
  verify the checksum, and complete a full restore with errors treated as
  fatal. Record only the backup reference, timestamps, restore result, schema
  revision and non-sensitive integrity checks. Never put keys, decrypted
  dumps or real rows in logs or GitHub. A listing of the backup's table of
  contents or an artifact sent after migration is not a pre-migration restore.
- Render and check the active reverse-proxy and edge policy for `/a`: no
  logging of campaign query strings, no response cache, and no outbound
  Referer with the query. Use synthetic labels, not personal data. A 404
  while disabled does not establish those properties.
- Treat missing evidence on either gate as a hold. After the approved
  migration and rollout, keep the flag off until the optional consent and
  handoff flows have been verified with authorized test identities.

Next: approve last-non-direct and policy version/click consent, cohort projections with unattributed and ledger parity; then separately deduplicated spend import with immutable FX and null-aware CAC/ROAS/LTV. No attribution-to-revenue or measurement claims from this slice alone.
