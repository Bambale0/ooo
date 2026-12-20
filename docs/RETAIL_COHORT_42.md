# New partner standard tariff: 42%

Default-off enrollment: `NEW_PARTNER_MARGIN_42_ENABLED=false`. Enable only
after checking the baseline rollout. The persisted Partner account profile,
not the API key or login identity, determines enrollment.

When enabled, newly created accounts snapshot the applicable published
standard prices at no less than procurement × internal FX / 0.58. The existing
cent-round-up floor applies. Unpublished cohort rates, established special
policies (including HappyWan), existing snapshots, negotiated rates and
accepted generations are not repriced by activation. An explicit subsequent
global tariff publication uses each eligible cohort's floor, while preserving
custom snapshots. Anonymous tariff displays show signup prices; authenticated
`GET /prices` and `GET /api/v1/catalog/pricing/me` show the partner's rates.

Rollback: turn off enrollment for future accounts; do not restamp accounts
created during the rollout or touch existing balances or accepted requests.
Before and after release, check counts by stored profile and compare existing
rate snapshots read-only. No schema migration is required.
