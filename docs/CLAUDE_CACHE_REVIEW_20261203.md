# Claude cache accounting — live review 2026-12-03 UTC

Catalog revision e227250750c791d1. Seven models were exercised with independent
5-minute cache creation, 1-hour cache creation, then a repeat of the 1-hour
prefix. All 21 native messages requests returned HTTP 200, complete output and
usage, and an isolated model-level request-count increment of exactly one.
The actual procurement increment matched the reviewed schedule. The observed
hourly write multiplier was 2x uncached input for every model. The observed
cache reads used the advertised cached-input rate. Monetary observation
precision is preserved in regression fixtures.

The seven model IDs: claude-opus-5, claude-fable-5-1, claude-fable-5, claude-fable-5-2, claude-haiku-5-5, claude-opus-4-8, claude-sonnet-5.

This change clears only the verified cache-related publication blocker and
adds the hourly token dimension. It does not mark a production smoke or
activate models, change existing retail rates or reprice historical requests.
The operator must provision the new dimension, verify partner price coverage,
routing and gateway settlement before publishing.
