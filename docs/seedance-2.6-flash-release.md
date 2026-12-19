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

This contract is blocked pending model-specific authenticated completion
evidence for both resolutions in both pricing modes. Do not copy the base 2.6
receipts or enable the route manually. Following independent review, pin the
new evidence digest and remove the Flash publication blocker in a separate
reviewed change. Use `python -m app.catalog.activate_seedance_26 --model
seedance-2.6-flash --evidence-file <private-file>` for rollback-only verification
before considering `--apply --revision <APP_REVISION>`. The activation checks
exact cost/usage, four prices and capability rows, and partner price snapshots.
Verify the exact deployed revision and the public catalog, docs and pricing.
