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
