# Developer example registry changes

## Unreleased: verified source examples in the API reference

- Public /docs, /guide and individual model examples link to the separate
  official integrations repository. Source sections are pinned to public commit
  [83877ae4](https://github.com/neuronych/api-integrations/commit/83877ae4c007371ecaff0ad394a73f4cf7385d5f).
- Existing model examples, their parameters, and model availability remain
  served by the current public model/API contract. Model cards show only
  example families verified for their API protocol; a source link is not
  entitlement or a claim that every optional input is supported by a client.
- Evidence: [integration CI](https://github.com/neuronych/api-integrations/actions/runs/50616880997)
  verified the offline quickstart, Python and TypeScript SDK build/tests and
  n8n JSON safe defaults. [Source quickstart changelog](https://github.com/neuronych/api-integrations/blob/83877ae4c007371ecaff0ad394a73f4cf7385d5f/examples/api-quickstart/CHANGELOG.md)
  marks the examples unreleased. SDKs are source-only previews with no
  registry install instructions; n8n templates are inactive/manual with
  placeholders and no live import/execution claim.

## Updating the registry

Use the approved official organization repository
(PUBLIC_INTEGRATIONS_REPOSITORY_URL; an empty/unapproved setting hides
the links). Before changing the pin, verify exact public commit, source contents,
safe placeholders, matching green CI, supported endpoints and runtimes, and
release/registry status. Do not copy SDK code or add links to private/personal
repositories. Show npm/PyPI install commands only after verifying the actual
authorized publication. Verify a clean n8n import/execution separately before
claiming it. Rollback: set the URL to an empty value to hide the links or revert
the docs diff; API behavior is unchanged.
