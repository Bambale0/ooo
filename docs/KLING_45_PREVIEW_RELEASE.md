# Kling 4.5 Preview release checklist

This is an internal staging contract. It does not publish or activate the model,
create retail prices, change provisioning, or mark a smoke run successful.

- Procurement: official catalog reviewed on 2026-12-18, 480p draft $0.0392/s,
  1080p final $0.1576/s. Retail is cost at current project FX divided by 0.65 (35% gross margin).
- Supports a prompt, first frame or a pair of boundary frames. Reject
  references/editing/extension. Use the fixed ratios in the machine-readable
  catalog; the guide alone additionally advertises adaptive frame inputs.
- The optional conversion route is disabled by default (KLING_45_DRAFT_CONVERSION_ENABLED=false).
  Keep it disabled until the separate draft-to-final workflow succeeds upstream. When enabled,
  submit a 480p draft and later convert it to 1080p with the returned internal
  generation ID. Resolve only the same partner/model in the seven-day
  window, keeping the original provider credential and billed duration. An
  accepted conversion consumes the slot; replay its original idempotency key.
  No fallback. Use a stored credential for draft-to-final, not a mutable
  server-wide fallback key.
- Release only after validating provider response/usage for paid paths in an
  explicitly authorized test, reviewing the concurrent Postgres admission and
  credential-rotation behavior, verifying capability/pricing rows, and reviewing
  the partner-facing documentation.
