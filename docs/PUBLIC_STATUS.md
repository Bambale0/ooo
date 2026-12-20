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
