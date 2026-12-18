# Seedance 2.6: internal integration hold

The native request validator recognizes Seedance 2.6. This is not a public release.
The slug is operator-blocked and its contract contains no procurement or retail
prices. No migration, backfill, routing fallback, or paid smoke is included.

Official catalog GET revision a47314b84070c74f returned 15% discounted USD rates
of 0.215 / 0.529 / 0.859 per second (720p / 1080p / 4K), with video-input
multipliers 0.5983 / 0.6016 / 0.6154. The official dedicated card served two
different versions during the 2026-12-18 check. Its 15% version listed
0.129 / 0.318 / 0.529 with video input; the 20% version listed
0.20216 / 0.49768 / 0.80872 without video input and
0.121 / 0.299 / 0.498 with video input. These are observations only.

Before activation, obtain the account-effective tariff or provider settlement
receipt for both modes and all tiers; approve retail prices independently.
The model-scoped receipt validator handles the documented reference minimum ceil(2/3 × output seconds) and exact
hundredth-second settled quantity. For 5s output and a 2.4s video reference,
billable duration is 9s, not the 8s old measured-reserve path would infer.
Admission retains the full documented input bound; the old measured-reserve
path is not applied. Synthetic wallet replay verifies settlement once after late receipt recovery.
Verify a real provider receipt before removing the hold.

## 35% no-reference planning scenario

Igor approved a 35% gross margin for planning against the three no-reference
machine-catalog observations. The dry-run computes Decimal cost × project FX
÷ 0.65 and rounds up to kopecks, preserving the requested margin.
`python -m ops.release.seedance_26_price_plan` reads the persisted project FX.
For an offline example use `--fx 83.2852`. This is not a supplier receipt:
the proposal is nonmutating, and unavailable reference-video prices do not
prevent calculating it. No price rows or draft capabilities are written.

## Rechecked catalog and staging

A repeat check of the machine catalog and EN/RU model pages returned the
same 15% policy and six rates. Input-video rows are USD 0.129 / 0.318 /
0.529 per second (720p / 1080p / 4K), matching each of the corrected
per-tier multipliers rounded to the three decimals shown on the card.
These are reviewed catalog terms, not an account settlement receipt.

`--include-video-input` previews all six rows. Explicitly invoking
`--register-disabled --revision <deployed APP_REVISION>` checks the current
live catalog and stages a disabled model, exact price rows and inactive
capabilities in one transaction. It rejects changes to existing rows,
explicitly active routes and drift. It never grants access, claims a
successful smoke or publishes the model. Account evidence and normal
release gates are still required to enable it.
