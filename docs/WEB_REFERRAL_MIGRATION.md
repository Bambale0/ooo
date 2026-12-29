# Web referrals without Telegram (GROWTH-03)

## Read-only preflight

On a read-only replica or restored snapshot, run
`psql -X -v ON_ERROR_STOP=1 -c 'BEGIN READ ONLY' -c "SET LOCAL statement_timeout = '10s'" -f ops/reports/web_referral_preflight.sql -c 'ROLLBACK'`.
Use credentials and connection parameters supplied separately. The report emits
counts only: no IDs, codes, customer details or money amounts. Missing categories
mean zero. The direct/invalid count overlaps the attribution categories.
A candidate is a historical Telegram attribution with an exact current partner
match and no competing canonical row; the report does not modify it.

## Rollout sequence

1. Preserve all stored first-touch decisions, including Telegram rows with no
   referrer (direct/invalid first entry), including those with no partner yet.
   Do not infer prior visits from existing web accounts. For the new web journey,
   carry only the first validated invite until registration consent, freeze the
   decision on activation, and prevent later links or OAuth from rewriting it.
2. Keep the existing unique canonical partner key and unique legacy Telegram
   key. Make the legacy key nullable only after adding the requirement that at
   least one identity be present. Backfill exact unique matches without
   generating commissions. Leave ambiguous and Telegram-only entries alone.
   Snapshot row counts and ledger aggregates independently before migration.
3. For settlements, prefer immutable canonical attribution. Keep Telegram-only
   development commissions possible with the legacy key. The credit and refund
   callers already pass partner ID; the development caller passes Telegram
   only. Keep the current rates and event keys. Bind reversals to the original
   commission; do not generate a reversal for a pre-rollout payment with no
   original commission. Do not recalculate history.
4. Introduce the signed/opaque web context, signup claim and UI behind a gate.
   Confirm current admin exclusions explicitly before enabling; legacy
   `bind_referral` does not itself enforce the configured admin exclusion.
   Test concurrent registration, late identity linking, no-ref first touch,
   self/cyclic attribution, duplicates and partial/full refunds on PostgreSQL.
5. Rollback by disabling web writes and retaining compatible dual reads. Do not
   restore a NOT NULL Telegram requirement once web-only rows are present;
   do not delete canonical attributions or ledger rows to force a downgrade.

This first change supplies the preflight only. It adds no route, schema change,
historical backfill or new commission. A production run is not implied by the
synthetic regression fixture.
