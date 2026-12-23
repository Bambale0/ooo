# Native vision admission reserve (2026-12-23)

Provider-capital admission previously treated a single 64x64 image in a
512-output-token request as a minimum 2,097,152 input tokens. With the
existing maximum cache-write and long-context pricing this held 2.62336 USDT
for GPT 6.2 Sol, even though its documented maximum input is 922,000 tokens.
Repeated upstream errors on Qwen also produced recent, unconfirmed provider
cost holds; those remain conservative and expire from admission according to
the existing cutoff, not from financial reconciliation.

Only reviewed self-contained inline still-image requests now use the smaller
verified bound. GPT 6.2 Sol keeps the full 922,000-input-token maximum from
its model API documentation; we do not invent a patch multiplier. Qwen 3.8
Max and Qwen4 Max retain the published worst-case processed image ceiling
of 16,777,216 pixels, 32x32 pixels per token and two vision delimiter tokens
per image, plus the non-image serialization bound and existing overhead.

Unverified images, public URLs, attached file/previous response references,
tools and all other models retain the previous opaque estimate. Image bytes
are neither changed nor rejected by this optimization; an unsupported
encoding uses the existing conservative path. Actual provider usage, partner
retail prices, cache billing, long-context pricing, output reserve, idempotency, admission lock, terminal holds, and all stored history are unchanged.

References:
- https://developers.openai.com/api/docs/models/gpt-6.2-sol
- https://argolink.io/en/models/gpt-6.2-sol
- https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions
- https://www.alibabacloud.com/help/en/model-studio/vision/
