# Operator model blocklist — 2026-12-04

The operator chose to continue only the four Gemini 4 variants out of the
20 previously unpublished models. The other 16 are explicitly disabled.
The existing 50 production models are unchanged. The production database
status transition was scoped to these 16 draft models, confirmed no active
grants or generation records, and preserved all pricing/history rows.

The authoritative reviewed operator list is `app/contracts/catalog.json`
(`operator_blocklist`). Both public and restricted enable gates reject
these models even if all other readiness flags are true. Import skips them
and native inference refuses new admissions; existing idempotent replay
semantics are unchanged. Admin contract metadata exposes the list.
Removal requires a reviewed change to the list and the normal release gates;
do not delete model or billing history. Gemini 4 Argon, Carbon, Hydrogen,
Neon are not on this operator list but remain subject to financial review.
