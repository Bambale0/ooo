import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        assert snapshot.valid_response("api", b'{"status":"ok","revision":"private"}')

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
        assert set(data) == {"generated_at", "fresh_for_seconds", "components"}
        assert "private" not in json.dumps(data)
        for filename, language in (("index.html", "en"), ("ru.html", "ru")):
            html = (dest / filename).read_text()
            assert f'<html lang="{language}">' in html
            assert 'src="freshness.js"' in html
