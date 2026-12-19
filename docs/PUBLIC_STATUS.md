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
against each `last_observed_at`; the HTML clears stale states automatically.
Publish English at `index.html` and Russian at `ru.html`. If storage/render fails,
serve the last files; detect and alert on snapshot age outside this publisher.
Run render even when the probe process fails; it must never invent a sample.

## Methodology and limits

- No key and no billable calls. HTTPS GET `/health` checks gateway reachability;
  HTTPS GET `/v1/models` checks response shape and a nonempty public catalog.
  Redirects are rejected. Only pass/fail and minute bucket are persisted;
  response bodies, internal revision, model IDs and errors are never published.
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
