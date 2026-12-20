import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from ops.status import snapshot


class StatusSnapshotTest(unittest.TestCase):
    def test_history_does_not_invent_observations(self):
        db = ":memory:"
        now = 1_800_000_000
        with sqlite3.connect(db) as conn:
            snapshot.add_observations(conn, now - 60, {"api": True, "catalog": False})
            snapshot.add_observations(conn, now, {"api": True, "catalog": False})
            snapshot.add_observations(conn, now, {"api": False, "catalog": True})  # same slot
            report = snapshot.summarize(conn, now)
            assert report["components"]["api"]["state"] == "operational"
            assert report["components"]["catalog"]["state"] == "outage"
            assert report["components"]["text"]["state"] == "unknown"
            assert report["components"]["api"]["windows"]["24h"] == {
                "scheduled": 1440, "observed": 2, "successful": 2,
            }
            assert snapshot.summarize(conn, now + 240)["components"]["api"]["state"] == "unknown"

    def test_invalid_or_empty_catalog_is_not_evidence_of_success(self):
        assert snapshot.valid_response("catalog", b'{"object":"list","data":[{"id":"model"}]}')
        assert not snapshot.valid_response("catalog", b'{"object":"list","data":[]}')
        assert not snapshot.valid_response("catalog", b'{"object":"list","data":[{}]}')
        assert not snapshot.valid_response("api", b"<!doctype html>")
        assert snapshot.valid_response(
            "api", b'{"status":"ready","checks":{"database":"ok","redis":"ok"},"revision":"private"}',
        )
        assert not snapshot.valid_response("api", b'{"status":"ready","checks":{"database":"ok","redis":"failed"}}')

    def test_cli_render_writes_only_public_aggregates(self):
        tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        state = tmp_path / "private" / "state.sqlite"
        state.parent.mkdir()
        with sqlite3.connect(state) as conn:
            snapshot.add_observations(conn, 1_800_000_000, {"api": True, "catalog": True})
        self.enterContext(patch.object(snapshot.time, "time", return_value=1_800_000_000))
        dest = tmp_path / "public"
        assert snapshot.main(["render", "--store", str(state), "--out", str(dest)]) == 0
        data = json.loads((dest / "status.json").read_text())
        assert set(data) == {"generated_at", "fresh_for_seconds", "monitor", "components"}
        assert "private" not in json.dumps(data)
        for filename, language in (("index.html", "en"), ("ru.html", "ru")):
            html = (dest / filename).read_text()
            assert f'<html lang="{language}">' in html
            assert 'src="freshness.js"' in html

    def test_fixed_probe_uses_public_readiness_path(self):
        requests = []

        def respond(request, *, timeout):
            requests.append((request.full_url, request.get_method(), timeout))
            return ProbeResponse(
                b'{"status":"ready","checks":{"database":"ok","redis":"ok"},"revision":"never-publish"}'
                if request.full_url.endswith("/readiness")
                else b'{"object":"list","data":[{"id":"never-publish"}]}'
            )

        with patch.object(snapshot, "build_opener", return_value=type("Opener", (), {"open": staticmethod(respond)})()):
            assert snapshot.probe("https://gateway.invalid") == {"api": True, "catalog": True}
        assert requests == [
            ("https://gateway.invalid/api/v1/readiness", "GET", 5),
            ("https://gateway.invalid/v1/models", "GET", 5),
        ]

    def test_probe_treats_access_denials_as_missing_but_5xx_as_failure(self):
        def respond(request, *, timeout):
            status = 403 if request.full_url.endswith("/readiness") else 503
            raise HTTPError(request.full_url, status, "private reason", None, None)

        with patch.object(snapshot, "build_opener", return_value=type("Opener", (), {"open": staticmethod(respond)})()):
            assert snapshot.probe("https://gateway.invalid") == {"catalog": False}

    def test_same_host_pilot_is_labeled_and_never_promotes_inference(self):
        database = Path("/missing-pilot-state.sqlite")
        dest = Path("/missing-pilot-view")
        outputs = {}
        with (
            patch.object(Path, "exists", return_value=False),
            patch.object(Path, "mkdir"),
            patch.object(snapshot, "write_atomic", side_effect=lambda path, value: outputs.update({path.name: value})),
        ):
            assert snapshot.main(["render", "--store", str(database), "--out", str(dest), "--local-pilot"]) == 0
        assert set(outputs) == {"index.html", "ru.html", "status.json", "freshness.js", "status.css"}
        report = json.loads(outputs["status.json"])
        assert report["scope"] == "local_same_host"
        assert "Host outages are not observable" in outputs["index.html"]
        assert "Падение хоста не измеряется" in outputs["ru.html"]
        assert all(component["state"] == "unknown" for component in report["components"].values())
        report.pop("scope")
        assert "Host outages are not observable" not in snapshot.page(report, "en")

    def test_gateway_outage_and_missing_probe_heartbeat_are_distinct(self):
        now = 1_800_000_000

        def offline(_request, *, timeout):
            raise URLError("private gateway offline")

        with (
            sqlite3.connect(":memory:") as conn,
            patch.object(snapshot, "build_opener", return_value=type("Opener", (), {"open": staticmethod(offline)})()),
        ):
            assert snapshot.summarize(conn, now)["monitor"]["state"] == "unknown"
            for t in (now - 60, now):
                snapshot.add_observations(conn, t, snapshot.probe("https://gateway.invalid"))
            report = snapshot.summarize(conn, now)
            assert report["monitor"] == {"state": "fresh", "last_probe_at": now}
            assert report["components"]["api"]["state"] == "outage"
            assert report["components"]["text"]["state"] == "unknown"
            assert "private gateway offline" not in json.dumps(report)
            stale = snapshot.summarize(conn, now + 180)
            assert stale["monitor"]["state"] == "stale"
            assert stale["components"]["api"]["state"] == "unknown"
            assert 'data-status="Unavailable">Unknown</td>' in snapshot.page(report, "en")

    def test_sqlite_read_snapshot_does_not_mutate_storage(self):
        now = 1_800_000_000
        with sqlite3.connect(":memory:") as conn:
            assert snapshot.summarize(conn, now)["monitor"]["state"] == "unknown"
            assert not conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()

    def test_revocation_gap_does_not_invent_observations_or_recovery(self):
        now = 1_800_000_000
        with sqlite3.connect(":memory:") as conn:
            snapshot.add_observations(conn, now - 121, {"api": False})
            snapshot.add_observations(conn, now - 60, {})
            snapshot.add_observations(conn, now, {"api": True})
            snapshot.add_observations(conn, now, {"api": False})
            report = snapshot.summarize(conn, now)
            assert report["monitor"]["state"] == "fresh"
            assert report["components"]["api"]["state"] == "unknown"
            assert report["components"]["api"]["windows"]["24h"]["successful"] == 1
            snapshot.add_observations(conn, now + 60, {"api": True})
            assert snapshot.summarize(conn, now + 60)["components"]["api"]["state"] == "operational"


class ProbeResponse:
    status = 200

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self, length):
        return self.body[:length]
