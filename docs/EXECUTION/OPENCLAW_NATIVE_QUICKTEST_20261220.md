# OpenClaw native protocols and first-run quick test / 2026-12-20

Follow-up to #369 after its successful PR CI and squash merge at 6dcd3694005bb421a86ad5cbd5b8344895fce12e.

- The OpenClaw card now offers Messages (Claude), Responses (GPT) and Chat Completions with separate provider IDs and exact catalog-filtered models.
- Standalone Claude first-request recipes use a temporary OpenClaw state/config directory and the local infer CLI. The key is prompted with hidden entry, held in process environment, referenced by the config, and not included in copied text. Existing settings unchanged; one billed request is explicit.
- No backend, pricing, SDK, grant or authentication compatibility changes.
- The installed OpenClaw 2026.11.4 CLI was exercised with a loopback synthetic Anthropic SSE server. It sent exactly one POST to /agents/v1/messages with model claude-sonnet-5-5 and the synthetic key, then returned OK NEURONYCH. No real API key or charged call. Sandbox prevented its optional health-lock write, not the request; exit 0.
- Test-first local render regression failed on the old guide (missing Anthropic recipe), then passed after change. Six local tests passed; Ruff, Python compilation, PowerShell and Bash syntax checks passed.
- Real partner-key inference is not yet verified. Production deployment of the original gateway is gated on main CI.
