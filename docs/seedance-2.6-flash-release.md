# Seedance 2.6 Flash (internal release checklist)

Native video: 720p/1080p, 4–30 whole seconds, text, frame conditioning and
multimodal references. USD/second reviewed on 2026-12-19 from the provider
catalog and model card: default 0.0863/0.173, video-input 0.0514/0.103. Publish
at project FX × USD cost ÷ 0.65, rounded up to a kopeck.

Inspect all four prices with
`python -m app.catalog.plan_seedance_26 --model seedance-2.6-flash --include-video-input`.
Disabled registration uses the same command with `--register-disabled --revision
<APP_REVISION>`; it checks the live catalog, uses persisted FX and stages only
the four Flash prices and inactive routes. This doesn't change other models.

Authenticated tests on 2026-12-19 completed in both resolutions, with 4
billable seconds for text and 7 exact billable seconds with a synthetic
three-second reference. Results were present and all four provider request
identities were distinct. The statuses supplied no separate settled USD
receipt. Catalog-inferred total: USD 2.1180, approximately RUB 178.97 at
84.50 RUB/USDT, below the approved RUB 210.00 cap. No repeat submits.
Only the reviewed manifest digest is tracked; request IDs remain private.

Use `python -m app.catalog.activate_seedance_26 --model
seedance-2.6-flash --evidence-file <private-file>` for rollback-only verification
before `--apply --revision <APP_REVISION>`. The activation checks exact
usage, four prices and capability rows, and partner price snapshots;
a build alone does not open the model. Verify the exact deployed revision
and the public catalog, docs and pricing.
