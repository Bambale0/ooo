# n8n: read-only model catalog template

In n8n 2.5.0 or later, use [Import from File](https://docs.n8n.io/workflows/export-import/)
and select `read-model-catalog.json`. In **Read public model catalog** replace
`https://api.example.invalid` with your trusted API origin, retaining
`/v1/models`. Run the workflow manually to read the public model IDs. The
workflow starts inactive, contains no credentials, does not create generations
and has no automatic trigger, redirect or retry. It deliberately ships with a
non-routable placeholder instead of a default live target.

This template only reads the catalog. It does not submit text, image or video
jobs, manage credentials, poll, or download generated media. The checked-in
test verifies the JSON structure and safe defaults, not a full n8n instance
import or execution.

### Generation templates

Import `generate-chat.json` or `generate-image.json`. Both are inactive and
manual, and point to a reserved placeholder host. Set the trusted HTTPS API
origin, select an enabled model, and attach your own n8n Header Auth credential
named `Authorization` with value `Bearer <API key>`. Keep the key out of node
parameters. Replace the ID placeholder with a unique, durably persisted operation
key before submitting and reuse it only for the identical request. These are
paid POSTs when configured; never connect the templates to an unattended trigger
without designing spending limits and durable per-operation keys. The templates
disable redirects, retries, and saved executions. Import and execution in a live
n8n instance are not verified by the offline template tests.

### Async video, manual safe checkpoints

Configure and execute `submit-video.json` once with a persisted operation
key. Save its returned `request_id`. Import `check-video.json` and use the exact
ID at that checkpoint; it only sends GET and cannot duplicate the submit.
If the response remains pending, check later. If done, use the same ID with
`download-video.json` for the binary result. If expired or failed, inspect the
reported status without resending the submit. An automated n8n Wait workflow
and live instance import remain release checks; these are manual templates.
