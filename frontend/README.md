# Editorial API cabinet

Next.js static App Router export. All account data is read from the same-origin
FastAPI session endpoint `GET /cabinet/integration-data`. No machine keys are
sent to React. The existing server-rendered cabinet owns billing, access checks,
generation, documents and authentication. The integration list and model profile
are the first migrated workflow; other navigation leads to existing pages.

Build with Node 22: `npm ci && npm run build && npm run typecheck`.
Browser tests: `npx playwright install chromium && npm test`.
The static build runs under `/cabinet-ui/`. It must be deployed with the Python
application; standalone hosting is not supported. The classic integration view
remains available using `/cabinet?section=integration&ui=classic`.

Do not merge without a committed npm lockfile, a passing vulnerability audit,
browser checks and the repository's existing full CI. No paid provider calls are
made by browser smoke tests.
