# Native text route circuit breaker

A burst of Qwen upstream HTTP 502s produced unknown procurement holds that
consumed the shared provider capital and temporarily blocked unrelated
healthy video and text models. The existing aggregate provider circuit
can miss a concentrated failure in one route when other models succeed.

The existing durable circuit ledger now also scopes synchronous native
text inference by model (across supported text protocols). Three consecutive
terminal errors with a recorded upstream 5xx within five minutes open only
that model's circuit. A real successful response interrupts the streak.
Client/validation/authorization rejects, timeouts without an upstream status,
and other ambiguous local errors do not count as confirmed route 5xx. Existing
aggregate provider and native image circuits remain unchanged.

Admission is fenced before any paid upstream submit or provider/partner
reserve ledger mutation. Existing idempotency receipts and accepted work
remain readable and recoverable. Existing financial holds are not written
off. The worker considers only open or recovering text model circuits, checks
the physical upstream health endpoint for free, then permits one genuine
client request at a time: after three successes closes; after a confirmed
failure reopens immediately. It never submits synthetic paid probes and does
not change model catalog availability, including any operator-disabled model.

Defaults: ARGOLINK_NATIVE_TEXT_CIRCUIT_CONSECUTIVE_FAILURES=3,
ARGOLINK_NATIVE_TEXT_CIRCUIT_WINDOW_SECONDS=300. No schema, tariff, public
model, SDK API or error-code change; retry 503 contract unchanged.
