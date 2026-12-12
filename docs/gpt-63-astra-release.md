# GPT-6.3 Astra rollout

- API requests use model `gpt-6.3-astra` on `/v1/responses` (client-run function tools permitted) or `/v1/chat/completions` (no tools). No provider-hosted tools or unpriced background mode.
- Four explicit token buckets. Procurement policy applies priority ×2; after 272,000 total input tokens, input/cache ×2 and output ×1.5. The multipliers stack. Reasoning is included in output billing.
- Standard RUB rates use the existing FX policy and protect a 42% minimum gross margin; authenticated higher custom rates are preserved. Accepted requests retain their original rate/FX snapshot. No historical repricing.
- After protected deploy, from the deployed image run `python -m app.catalog.gpt_63_astra` to verify the supplier catalog and preview standard rates. If approved, `--apply` stages the model, rates and routing capabilities as draft and does not send any inference.
- Before enabling, retain successful real smoke evidence with an exact model/status and valid usage; any failed or ambiguous response is not a successful smoke. Use existing authenticated gate and enable endpoints, not direct status edits. When public, verify model availability, public/authenticated rates and the external documentation. Do not send a launch promo for an unverified draft.
