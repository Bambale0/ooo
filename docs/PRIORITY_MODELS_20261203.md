# Priority ArgoLink model prices — 2026-12-03

Scope: 18 requested models; all four Gemini 4 variants. Upstream revision: e227250750c791d1.

Retail price = actual upstream effective USD procurement × current platform FX × 1.30,
rounded to RUB kopecks, independently per billing unit. For a video-reference multiplier,
the effective tier rate is multiplied by the published multiplier, conservatively rounded
up to the ledger's six-decimal procurement precision. Reference video seconds and
settlement semantics still require provider-specific integration tests before enablement.
Gemini Omni does not charge extra for reference assets per upstream documentation.
A missing cache-write rate is not interpreted as zero; the price is omitted and requires
review before publication. Claude 1h cache-write is not advertised in this snapshot.
Grok Imagine Image 2.0 edit procurement was observed at USD 0.08 in observations.json;
do not enable edits based on the USD 0.015 generation rate.

Preview: python -m app.catalog.priority_20261203
Draft-only apply (after CI and review): python -m app.catalog.priority_20261203 --apply

The operation is transaction-scoped, uses existing price history and snapshot logic,
refuses non-draft or smoke-verified models, and never enables a model or grants provider
capabilities. Existing custom partner rates are preserved by the normal pricing path.
This is the pricing/draft registration stage; runtime contracts, request validation,
public docs, provider capabilities, live smoke and release gates are separate work.

## Reviewed text pricing rules

The provider's individual GPT-6.2 cards document Priority ×2 and prompt >272,000 tokens: input/cache ×2 and output ×1.5, multiplicative with Priority. The Claude 5.5 cards document 1-hour cache write = 2× input. These rules are separate from base procurement and frozen at admission; settlement uses actual reported tokens. Initial exposure is limited to the upstream native protocol for each of the nine text models. Unadvertised positive cache-write usage fails closed rather than inventing a tariff. Other models remain draft-only until their runtime contracts are verified.

## Live accounting evidence (2026-12-03)

Carbon and Neon returned successful native Chat Completions with no cache token field, while the independent model statistics showed respectively 7,433 and 7,435 cache tokens for their first requests, and 7,424 and 7,435 on the repeated requests. Messages conversion also omitted 7,423 and 7,437 cached tokens. Responses returned zero cache in both probes and therefore did not establish cache-hit correctness. These two models must not be enabled until the provider returns complete per-request usage. Argon and Hydrogen were tested only on cache misses; conservatively block the Gemini 4 family pending a positive cache-hit accounting check. Never derive partner charges from concurrent aggregate usage counters. The seven other first-probe token cost estimates matched the supplier's model-level actual_cost when requests count was exactly one.

Live Priority probes for GPT-6.2 Sol/Astra matched effective procurement doubled; Claude Opus/Sonnet each returned 13,859 hourly cache-write tokens with the exact documented 2× input rate confirmed in provider statistics. GPT Responses exposes nested cache_write_tokens (zero in these probes). Parse it as an input subset, reject impossible combined counts; positive write and TTL-specific economics still need live confirmation before publication.

Public text metadata for all nine text contracts was verified against the upstream public catalog on 2026-12-03. Public visibility remains governed by production status. Restricted activation also respects explicit publication blockers. Gateway tests cover the complete partner-authenticated settlement and idempotent replay path for Claude 5.5 and Grok 4.7 with provider responses based on the verified usage dimensions.
