# Gemini 4 native accounting review

Provider catalog 935ba1be1da55345. Chat Completions and Messages omit
billable cached input. Responses did not establish reliable cache coverage.
Native /v1beta/models/{model}:generateContent returned exact per-response
usageMetadata for all four models and matched isolated provider procurement:
Argon 9141 prompt / 5649 cached / 8 output = USD 0.00457734;
Carbon 4970 / 4448 / 1 = USD 0.00089928;
Hydrogen 5244 / 3195 / 2 candidate + 10 thought = USD 0.0010209375;
Neon 14691 / 12634 / 2 candidate + 18 thought = USD 0.00250983.

The partner-facing synchronous JSON endpoint is POST /v1/gemini/generateContent
with model in the JSON envelope, forwarded to the native provider URL. Never
route these four models through the lossy OpenAI/Anthropic conversions.
Prompt count includes cached content; thought tokens are billable output.
Unknown/inconsistent usage retains existing reconciliation behavior.
The current route does not support SSE, explicit cache resource IDs or provider
file IDs, multiple candidates or non-text output; do not silently degrade them.
Existing tariffs, billing snapshots and other model contracts are unchanged.
Release requires CI, deployed revision, price coverage, capability checks,
and post-publication verification. Prior converted responses are not repriced.
