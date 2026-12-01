# Payment methods and interrupted invoice creation

Decision confirmed by the owner on 2026-10-30: Lava.top and Crypto Bot must be
available together in the Telegram cabinet; enabling one must not hide the other.

## Explicit selection

When both integrations have credentials, Balance -> Top up presents SBP / Lava.top
and Crypto Bot / USDT / TON. The selected provider is persisted in the SQL dialog
and confirmation payload. It does not change with the global PAYMENT_PROVIDER
setting or a process restart. New explicit confirmations use invoice_create_selected;
legacy confirmations and the existing partner API keep their compatibility path.
No silent provider fallback is allowed. Disabled methods fail without creating an
invoice. Existing actor ownership, confirmation, and invoice idempotency are retained.

The existing Lava.top checkout surcharge applies only to Lava.top. Crypto Bot uses
the existing RUB invoice amount and does not require the Lava buyer email. Balances
are still credited only after independently verified payment, never on invoice creation.

## Interrupted creation

A persisted creating claim without a provider reference is not proof that Lava.top
accepted or rejected the request. Refresh and the background reconciliation worker
move only expired, unpaid, uncredited Lava claims to creation_unknown, record safe
diagnostics and enqueue one deduplicated admin notice. There is no provider POST,
refund, balance change, or inference that an absent invoice-list match is definitive.
Live claims, known provider IDs, paid/credited records and Crypto Pay are untouched.
The partner sees that creation is unconfirmed, rather than an endless creating label.

Polling shutdown drains tracked cabinet updates before aiogram closes its Bot session.
The existing worker_shutdown_grace_seconds setting bounds this drain; the current
host Compose grants a 60-second stop grace. Forced exits are still covered by the
persisted-claim recovery path. No credentials or message content are logged.

## Verification

Regression coverage exercises both methods, fee isolation, email requirements,
provider pinning across restart/default changes, duplicate confirmation, tenant
isolation, expired/live claim distinctions, and bounded graceful shutdown.


## Bank cards and PayPal via Lava.top

The current [provider OpenAPI contract](https://gate.lava.top/docs/documentation.yaml)
and [developer portal](https://developers.lava.top/en) document the following
custom-price invoice combinations:

| Selection | Currency | paymentProvider | paymentMethod |
|---|---|---|---|
| lava_top | RUB | PAY2ME | SBP |
| lava_card | RUB | PAY2ME | CARD |
| lava_visa | USD | UNLIMINT | omitted |
| lava_paypal | USD | PAYPAL | omitted |

The Telegram cabinet and web cabinet use the same available method list. The
partner API supports optional payment_method; omitted retains the existing
PAYMENT_PROVIDER default. A method-specific idempotency conflict is rejected,
not switched to a different checkout. Existing invoice IDs remain valid.

The three new flags default to false until merchant checkout validation:
LAVA_TOP_CARD_ENABLED, LAVA_TOP_VISA_ENABLED, LAVA_TOP_PAYPAL_ENABLED.
The configured offer must support dynamic pricing and the specified currencies.
Check the author payment settings and create an unpaid operator-only test
invoice for each enabled route. Do not equate an invoice URL with a successful
payment. Guest card availability through PayPal depends on region and provider.

The request always specifies the desired RUB credit. The existing gross RUB
snapshot and surcharge policy remain intact. For USD checkout, convert using the
persisted observed/operator RUB/USDT rate (USD/USDT equivalence is the existing
treasury policy; the internal valuation floor is excluded from conversion).
ROUND_HALF_UP to cents; retain the exact USD quote and rate in fx_snapshot before
the external POST. Telegram previews an estimate before invoice creation and
displays the exact amount after it; the web invoice list and API return
checkout_amount and checkout_currency. No raw card data enters this service.

All provider reads, webhook credit and admin reconciliation validate the
immutable checkout amount/currency. A matching paid USD invoice credits
requested_rub once; paid_asset and paid_amount retain USD, paid_usd_rate is 1.
No schema migration is necessary. Existing RUB invoices, development invoices,
and manual refund workflow remain unchanged. No automatic chargeback processing
has been added; monitor refund/dispute events in the Lava.top author account and
use the audited confirmed refund flow.

Disable an unavailable route using its flag, while keeping the new reconciliation
code running for already-created USD invoices. Do not roll back to an older
RUB-only settlement implementation while outstanding foreign currency invoices
exist. For runtime smoke, create unpaid invoices only unless a separate real
payment is authorized.
