# CA-02-B: existing cabinet model profile

Go to Model Integration → Model API and open a model. Quick Start adds
three next steps to the existing model profile in the React cabinet and
shared API Studio screen:

1. Check whether your account has any active external API key and open the
   existing keys screen. The panel only receives a boolean; creation,
   one-time copying, and revocation still use the existing key screen.
2. See the same balance plus credit limit shown in the cabinet. A positive
   balance is not a quote or a quota promise. Non-positive balances link
   to the existing balance settings.
3. Review the current model's validated request example and open the
   reference or the existing Playground. Opening and viewing are read-only.
   Inspect the configured request and its current quote before an explicit
   submission. External requests can be billable.

The private session selects the account; draft/disabled or inaccessible
models remain unavailable through the same catalog path. No new tracking
events, account mutations, keys, ledger entries, or provider calls are
needed to display the panel. The payload does not contain any key identifier,
hash, name, or prefix. The existing price and playground policies stay intact.

This slice does not implement a separate bot chat or classic cabinet flow.
Verify native Telegram and physical iPhone after work on CA-01-A/B and #302;
do not infer those results from React mobile browser verification. No schema,
public SDK update or registry publication is needed for this UI-only change.

## Result and recovery

- A text/image HTTP response must contain the expected successful result.
  An accepted async job is still pending. For video, retain the request ID;
  poll its status with bounded GETs, or use the existing webhook contract.
  Download only from the documented authenticated route once complete.
- Never repeat an uncertain POST with a new key. Check history or status
  first; persist the original body and idempotency key. Retrying that
  operation requires the same body and key and explicit confirmation.
- 401/403: check your session or permissions. 402: check available balance
  and the current quote. 422: correct parameters. 429: wait, honoring
  Retry-After when supplied. For a terminal failure, inspect the safe status
  before deliberately starting a new operation.
- Send only the request ID and high-level error category to support. Do not
  share keys, prompts, payload dumps or signed download URLs.
- Neither opening an example nor polling a status creates a successful
  generation milestone. See the existing growth definition for verified
  terminal results and separate paid-success accounting.
