# Seedance 2.6: internal integration hold

The native request validator recognizes Seedance 2.6. This is not a public release.
The slug remains operator-blocked. Catalog procurement terms are reviewed
below; no public prices, migration, fallback or paid smoke are included.

Official catalog GET revision a47314b84070c74f returned 15% discounted USD rates
of 0.215 / 0.529 / 0.859 per second (720p / 1080p / 4K), with video-input
multipliers 0.5983 / 0.6016 / 0.6154. The official dedicated card served two
different versions during the 2026-12-18 check. Its 15% version listed
0.129 / 0.318 / 0.529 with video input; the 20% version listed
0.20216 / 0.49768 / 0.80872 without video input and
0.121 / 0.299 / 0.498 with video input. These are observations only.

Before activation, verify both modes against authenticated live usage and recheck
all six official rates. Use actual account receipts when supplied; otherwise
label the amount calculated from the reviewed table as inferred.
The model-scoped receipt validator handles the documented reference minimum ceil(2/3 × output seconds) and exact
hundredth-second settled quantity. For 5s output and a 2.4s video reference,
billable duration is 9s, not the 8s old measured-reserve path would infer.
Admission retains the full documented input bound; the old measured-reserve
path is not applied. Synthetic wallet replay verifies settlement once after late receipt recovery.
Verify real authenticated usage for both modes before removing the hold.

## 35% no-reference planning scenario

Igor approved a 35% gross margin for planning against the three no-reference
machine-catalog observations. The dry-run computes Decimal cost × project FX
÷ 0.65 and rounds up to kopecks, preserving the requested margin.
`python -m ops.release.seedance_26_price_plan` reads the persisted project FX.
For an offline example use `--fx 83.2852`. This is not a supplier receipt:
the proposal is nonmutating, and unavailable reference-video prices do not
prevent calculating it. A preview never writes price or capability rows.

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
successful smoke or publishes the model. Live mode evidence and normal
release gates are still required to enable it.

## Activation after reviewed smoke

1. Deploy the staging revision normally and stage the six disabled variants
   using the exact-revision registration command above. Verify the model is
   absent from public listings and has no active routes.
2. Collect private authenticated usage for two distinct completed supplier jobs,
   one in each billing mode. Match each request ID, requested duration, tier and
   completed status to the authorized job. Use a minimal receipt manifest with
   model, source `authenticated_provider_usage`, and exactly two receipts.
   Each receipt needs `mode`, `resolution`, `requested_duration`, `status`,
   `request_id`, `usage` and `cost_evidence`. When available use
   `cost_evidence: account_receipt` and exact decimal string
   `settled_provider_cost_usd`; if the supplier response has no USD charge,
   use `cost_evidence: catalog_inferred` with no charge field. In the latter
   case do not report the computed amount as a provider debit.
3. In a separate reviewed commit, remove only this slug's operator blocklist
   entry and publication blocker, and pin the SHA-256 of the reviewed manifest
   as `activation_evidence_sha256` in the contract. Keep the receipt file
   private and exclude real job IDs from code. Update the exact blocklist
   regression to reflect the deliberate decision. Deployed code does not
   activate the staged disabled row by itself.
4. Deploy the exact activation revision. Run
   `python -m ops.release.activate_seedance_26 --evidence-file <private-file>`
   first. The dry run verifies both modes, live rates, six exact route/price
   rows, the 35% margin floor and existing partner snapshots in a rollback
   transaction. On approval, repeat with `--apply --revision <APP_REVISION>`.
   Then verify readiness revision, model state and both public model and price
   listings; no new generation is needed for the read-back.
