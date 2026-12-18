# Seedance 2.6: internal release record

The protected source review pins the SHA-256 digest of the private, authenticated
usage manifest. It contains distinct approved 720p requests: 4 output/billed
seconds without reference video and 4 output/8.04 exact billed seconds with
reference video. The provider status response did not contain a USD debit;
procurement totals from those requests are catalog-inferred, not reconciled
account charges. Real job IDs and the manifest remain outside Git.

The 18 December supplier card initially showed competing 15% and 20% responses.
Repeat no-cache review of the machine catalog and EN/RU model pages returned the
same 15% policy. Reviewed USD/sec rows:

| Mode | 720p | 1080p | 4K |
|---|---:|---:|---:|
| Default | .215 | .529 | .859 |
| Video input | .129 | .318 | .529 |

Input rates match tier multipliers rounded to the card's three decimals. The
signed-off pricing rule is exact project FX × cost ÷ 0.65, rounded upward to
kopecks. The worker uses authoritative exact hundredths on reference jobs,
rejects missing/inconsistent evidence and reserves the full documented input
bound before submission. For a 5s output and 2.4s video reference, the 2/3 input
minimum yields 9 billable seconds, not the legacy 8-second smaller hold.

## Deploy, stage disabled, then activate explicitly

The deployed image contains both modules. Merging and deploying never mutate
the DB and do not enable a model. Public docs/catalog, media uploads and
generation admission also require its verified production gates.

1. Verify the deployed revision and use
   `python -m app.catalog.plan_seedance_26 --include-video-input` to preview all
   six prices at persisted project FX.
2. Run `python -m app.catalog.plan_seedance_26 --register-disabled --revision
   <APP_REVISION>` only on the exact deployed revision. It reads the live
   catalog and atomically stages six prices, six inactive cost-capped routes
   and a disabled model. Existing different prices/routes or catalog drift
   stop the transaction. No smoke is claimed.
3. Pass the original private reviewed file using
   `python -m app.catalog.activate_seedance_26 --evidence-file <private-file>`.
   Docker stdin is supported using `docker exec -i` and
   `--evidence-file /dev/stdin`. The dry run always rolls back; it verifies the
   pinned digest, both mode receipts, live rates, six exact route/price rows,
   35% margin floor and existing price snapshots. On approval, repeat with
   `--apply --revision <APP_REVISION>` to mark the evidence-verified model gates
   and enable it using the normal release check in one transaction.
4. Verify readiness revision, model state and both public model and price
   listings. Do not start a generation just to verify deployment. If an
   eligibility check fails, the transaction leaves the model disabled; do not
   bypass the gate or overwrite existing partner rates.
