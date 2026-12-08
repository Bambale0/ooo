# HappyWan (ArgoLink base)

Native endpoint: `POST /v1/videos/generations`, `model: happywan`. The legacy
gateway and fallback providers do not accept this model. Supported sizes:
480p, 720p, 1080p. Requested non-edit output duration: 2–45 seconds. Edit
derives output duration from the first source video. References are supplied as
HTTPS input URLs; video reference length is added to output length. Images and
audio are not charged per second.

The live procurement and admission FX snapshot determine the unrounded
rate in rubles. Standard billing uses procurement ÷ 0.80 and rounds the
total charge up to one kopeck. The approved stable Only_tm partner UUID uses
procurement + 1.50 RUB per billed second, rounded half up at settlement.
Neither a display name nor the body can select a tariff. Other models do not
use this policy.

The initial procurement hold is bounded by the documented input duration
limit, not caller-provided length. With video inputs the provider's
`usage.billed_seconds_exact` (hundredths of a second) is required to settle.
If it is missing, invalid, or exceeds the admitted bound, the job is sent to
usage reconciliation without an estimated customer charge. Photo and audio
reference seconds are excluded.

## Release gate

- Dry-run the exact release with `python -m app.catalog.happywan`; it verifies
  the reviewed fixture against the live public provider catalog and production
  receiving FX. Confirm the contracted route rates also match before staging.
- Stage scoped draft rows with `python -m app.catalog.happywan --apply`; no
  public enablement and no smoke flag are written.
- If an authorized provider smoke is required, set
  `HAPPYWAN_SMOKE_ADMIN_PARTNER_ID` to the verified administrator partner UUID.
  Only that active partner whose linked Telegram ID matches the configured
  Telegram operator, using its scoped partner API key,
  can call the draft model via the native endpoint. This does not grant
  access to other accounts or expose the model in catalog. Keep the fixture
  and evidence, including exact usage for video refs.
- Identify the approved stable Only_tm API partner UUID from the linked
  Telegram account. Set `HAPPYWAN_ONLY_TM_PARTNER_ID`; do not key a price to
  the mutable Telegram username. Confirm native endpoint and published price
  readback after the production enable gates are verified.
