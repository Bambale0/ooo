# Agent quickstart / 2026-12-20

Baseline: 38f219fa58f816e3061a9e611f41745e8f79323c on main.
Skills pinned at .agents e4a2e491647fb9d88a61e50f1f05f5059235f09f:
documentation, test-driven-development, verification-before-completion.

## Scope and acceptance
- Add RU/EN copy-ready agent guides to existing public /docs and /guide; no new
  documentation origin, framework, or dependency. Public model selectors use the
  same production/catalog access query and canonical text contracts.
- Windows PowerShell, Bash on macOS/Linux, and GUI-specific instructions.
  Keys are entered in the local client, not the public web page.
- Existing native /v1 API requires a unique Idempotency-Key. Generic clients may
  not send it. Add a separate text-only /agents/v1 convenience route; no change
  to SDK paths, auth, grant checks, reserve/settle, or provider adapters.
- An absent key means a newly generated operation key. An identifiable SDK retry
  without an operation key is rejected; retries without a stable client key or
  retry indicator cannot be deduplicated and are explicitly documented as new
  billable operations. Explicit valid keys keep the native replay semantics.
  No gateway-level automatic retry, no prompt hash deduplication.
- Claude Code Messages; Codex Responses; Cline, Continue, Copilot, OpenClaw,
  Hermes, OpenCode, ZCode, JetBrains and Grok Build chat. Check client version
  and model support before live use. Cursor is conditional; Codex desktop,
  Claude Desktop/App, ChatGPT, Gemini CLI and Antigravity do not claim verified
  direct connectivity. See official client documentation links on every
  applicable card.
- No migrations, prices, permissions, production key, or paid calls changed.
- Public SDK repository README describes the existing strict endpoint and
  explicit idempotency; its examples and SDKs remain compatible and should
  continue using that endpoint, not the convenience path. No new SDK package
  release is needed.

## Verification
- Local isolated rendering against the repository catalog: model filtering,
  empty catalog, copy target IDs, RU/EN, JSON and Python snippets (3 passed).
- Local syntax compilation, JS syntax check, Ruff on touched Python files
  with project import classification: passed before the final link polish.
- CI regression tests exercise public docs boundaries and gateway auth,
  strict native behavior, replay, synthetic upstream billing and retry rejection.
- No real client binaries or live charged requests tested. Do not mark the
  guide or client integration as production verified until CI and smoke pass.
