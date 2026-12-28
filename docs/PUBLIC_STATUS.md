# Independent public API status (GROWTH-08)

This first slice supplies a read-only probe and a static status page for an
independent host. It does **not** configure a host or publish a status URL.

## Run

Deploy Python 3.12 and these tools independently of the API, with HTTPS egress
to the configured public API origin and a private persistent directory. Run
these commands once per UTC minute on one scheduler (use a lock so successive
runs do not overlap). Keep the database outside the static document root.

```sh
python -m ops.status.snapshot probe --origin "$STATUS_API_ORIGIN" --store /var/lib/status/state.sqlite
python -m ops.status.snapshot render --store /var/lib/status/state.sqlite --out /srv/status/public
```

Serve only the generated directory, without directory listing. Set a short
cache TTL (at most 60 seconds). JSON consumers must enforce `fresh_for_seconds`
against each `last_observed_at` and `monitor.last_probe_at`; a fresh render cannot rescue an expired heartbeat. HTML starts unknown without JS and promotes only sufficiently fresh observations.
Publish English at `index.html` and Russian at `ru.html`. If storage/render fails,
serve the last files; detect and alert on snapshot age outside this publisher.
Run render even when the probe process fails; it never creates or mutates the database. Keep the last published files if rendering fails. The `generated_at` timestamp is publication time, not proof the monitor ran.

## Methodology and limits

- No key and no billable calls. HTTPS GET `/api/v1/readiness` checks the API, database and Redis;
  HTTPS GET `/v1/models` checks response shape and a nonempty public catalog.
  Redirects are rejected; 401/403/429 leave a gap rather than pretending that a blocked observer establishes downtime. The monitor records a completed cycle separately from component results. Response bodies, internal revision, model IDs and errors are neither stored nor published.
- Per component, two consecutive matching one-minute results produce an
  operational/unavailable state, and a mixed pair, a gap or observations older
  than three minutes mean unknown. Updates are independent across components.
- Window counts show successes / observations and observations / scheduled
  one-minute slots for trailing 24 hours, 7, 30 and 90 days (UTC).
  Duplicates retain the first sample; missing samples are not considered uptime.
  This is a measurement from one vantage point, not an SLA. No historical
  observations are fabricated or backfilled.
- Text, image, video, cabinet, payments and webhook statuses remain unknown
  until approved safe probes or terminal-outcome aggregates exist.
  No inference health or latency is inferred from liveness.
- Distinct host/DNS/storage, ownership, incident updates/admin/audit, per-region
  coverage, maintenance and end-to-end outage drill are launch gates, not
  present in this slice. No automatic incident notifications are sent.

## Test

```sh
python -m unittest discover -s tests -p test_public_status_snapshot.py
```

## Local-only operator pilot on the API host

This intentionally does **not** satisfy the independent-public release gates. It cannot observe an outage of its own host or establish external reachability. Never point DNS, a tunnel, public reverse proxy, or product links at it. `--local-pilot` labels both locales and sets `scope: local_same_host` in JSON. It does not expose a server automatically.

1. On the operator's approved console, stage only the two `ops/status` Python files from an exact reviewed commit in a root-owned read-only code directory, e.g. `/opt/neuronych-status-pilot`. Do not reuse the app account, containers, environment files, deployment, or database. The script runs on stock Python 3.10 or later; the repository test suite itself runs on CI's project Python. No packages, credentials, API tokens, DSNs or provider keys are needed.
2. Give the worker its own system user with no login and `umask 0077`. Use `/var/lib/neuronych-status-pilot/private/state.sqlite` with parent directory mode `0700`. Put exactly the five generated files under a separate `/var/lib/neuronych-status-pilot/view/`. Grant only a dedicated reader read access to that directory, never to `private/`. Use a small capped existing filesystem allocation (e.g. 128 MiB total, including logs) rather than changing the prod root volume. If the quota cannot be applied, do not enable the timer until there is an approved storage cap. SQLite prunes minute samples and heartbeat to 90 days; a quota is an additional physical bound.
3. Run an owned systemd `Type=oneshot` worker with a minute `OnCalendar=*-*-* *:*:00`, `AccuracySec=1s`, `Persistent=false`; a timer does not overlap an active service. Use `TimeoutStartSec=45s`, `MemoryMax=96M`, `CPUQuota=25%`, `TasksMax=32`, `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=true`, `PrivateTmp=true` and `ReadWritePaths=` limited to the two pilot paths. Use a short expiry/rotation policy for its unit logs. Run the existing fixed `probe` command from the code directory and render as a separate unit command even if the probe fails (systemd `ExecStartPost` is not executed on a failed `ExecStart`; explicitly handle both outcomes in a small worker wrapper). Log stage outcome/code only. Fail closed if initial render, DNS, cert validation or storage preflight fails. Do not edit APIX, firewall, nginx, API settings, or production health routes.
4. First render **without** live observations using `python3 -m ops.status.snapshot render --local-pilot --store .../private/state.sqlite --out .../view`. Verify both languages, `scope`, zero observations and all components Unknown. When reviewing the UI, serve this generated directory read-only as its dedicated reader on `127.0.0.1:18767` (preflight the port), with no mounted/symlinked external paths, no directory browsing, and no listener on `0.0.0.0` or `::`. For the initial smoke only, a bounded, foreground `python3 -m http.server 18767 --bind 127.0.0.1 --directory .../view` is sufficient against the dedicated directory containing `index.html` and exactly the five generated files; stop it after the check. Access via the owner's approved private console/SSH local port forward, never expose it publicly.
5. After the owner approves periodic calls, run one foreground cycle against the fixed production HTTPS origin: only `GET /api/v1/readiness` and `GET /v1/models`, no authentication, redirects, provider usage, or writes to the API. Verify statuses and response contracts without logging bodies. Confirm the application readiness is unchanged. Check four minutes later that stopping **only** the timer moves the view to Unknown, while the API continues healthy; restart only the pilot timer if authorized. No real outage should be triggered for this test. Never infer inference or public uptime from the result.
6. Roll back via stop/disable the pilot timer, worker and any local viewer, then remove only their unit definitions/code after confirmation. Keep the private database and measurements for inspection unless separately authorized to delete. Confirm no listening pilot port remains and normal API readiness is unaffected. No shared service restart is needed.

## Independent pilot and rollback

Use one owner-approved Linux VM with its own provider/edge and persistent
volume, not the API host, database cluster, application reverse proxy, or
a customer/payment server. An already-owned, explicitly authorized VM in a
different failure domain adds no new purchase; none is selected here. GitHub
Actions schedules are not a substitute for this one-minute design: the
[official service documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)
documents a five-minute minimum and possible delays/dropped runs.

1. Choose a neutral status hostname and named incident owner. Confirm the
   TLS certificate and separate static service, egress restricted to the
   verified API HTTPS origin/443, DNS resolvers and IPv4/IPv6 behavior. Do
   not supply keys, proxy credentials, application DB/Redis access, or a
   user-provided origin. Verify both public routes match their production
   contracts before enabling a timer. No probe uses POST or generation.
2. Run with an unprivileged user, umask 077 for the private directory,
   read-only application code and SQLite outside the document root. Use a
   one-minute systemd timer or equivalent, a non-overlapping lock, an
   execution deadline below one minute and separate probe/render outcomes.
   Start with a fresh private SQLite file, not any experimental run with the old readiness path. First publish with no data; HTTP and UI must report unknown.
3. Separately monitor GET /status.json for unavailable host, old
   `generated_at` or `monitor.last_probe_at` (180 seconds). Serve HTTPS,
   deny directory listing, limit to the five generated filenames, set
   correct MIME types and short shared-cache TTL (≤60 s). Enforce a
   sensible rate limit at that independent edge. Validate no private files,
   upstream identifiers or origins are exposed.
4. Only on staging/controlled fixtures: simulate 503/timeout for the API,
   healthy catalog while API fails, a denied observer, missing local
   writer, process restart, and stale snapshots. Verify the independent
   public page survives API failure and that the browser presents unknown
   when a timer stops. Real traffic must not be used to fake historical data.
5. Link it from the main product only after an authorized independent smoke
   and owner review. Roll back by removing the links/route advertisement,
   stopping the probe timer and serving a plain unknown/retired page; retain
   private SQLite for investigation. No API auth, billing, upstream, or
   database changes are part of rollback.

This is a pilot for two measured components from one vantage point. Cabinet,
payments and inference remain unknown. Incident editing/audit and maintenance
markers, opt-in communications, latency distributions, and multi-region
quorum are not included. Do not promise #267 completion from this slice alone.
