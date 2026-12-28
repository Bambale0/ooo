"""Render a provider-neutral status snapshot on an independent host."""

import argparse
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

UTC = timezone.utc  # noqa: UP017 - the operator host runs Python 3.10
INTERVAL = 60
FRESH_FOR = 180
WINDOWS = {"24h": 1, "7d": 7, "30d": 30, "90d": 90}
PATHS = {"api": "/api/v1/readiness", "catalog": "/v1/models"}
# A denied/rate-limited public probe has no evidence about the API itself.
INCONCLUSIVE = frozenset({401, 403, 429})
LABELS = {
    "api": ("API readiness", "Готовность API"),
    "catalog": ("Model catalog", "Каталог моделей"),
    "text": ("Text inference", "Генерация текста"),
    "image": ("Image inference", "Генерация изображений"),
    "video": ("Video submission and delivery", "Запуск и выдача видео"),
    "cabinet": ("Cabinet", "Личный кабинет"),
    "payments": ("Payments", "Оплата"),
    "webhooks": ("Webhook delivery", "Доставка вебхуков"),
}
STATES = {
    "operational": ("Operational", "Работает"),
    "outage": ("Unavailable", "Недоступно"),
    "unknown": ("Unknown", "Нет данных"),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def valid_response(component, body):
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return False
    if not isinstance(data, dict):
        return False
    if component == "api":
        checks = data.get("checks")
        return (
            data.get("status") == "ready"
            and isinstance(checks, dict)
            and checks.get("database") == "ok"
            and checks.get("redis") == "ok"
        )
    items = data.get("data")
    return (
        data.get("object") == "list"
        and isinstance(items, list)
        and bool(items)
        and all(isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"] for item in items)
    )


def probe(origin):
    """Same fixed, unauthenticated HTTPS GETs; no redirects, writes, or payloads are retained."""
    parts = urlsplit(origin)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or parts.path not in ("", "/")
    ):
        raise ValueError("An HTTPS API origin without credentials or path is required")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    results = {}
    for component, path in PATHS.items():
        try:
            request = Request(origin.rstrip("/") + path, headers={"Accept": "application/json"})
            with opener.open(request, timeout=5) as response:
                body = response.read(1_048_577)
                results[component] = (
                    response.status == 200 and len(body) <= 1_048_576 and valid_response(component, body)
                )
        except HTTPError as exc:
            if exc.code not in INCONCLUSIVE:
                results[component] = False
            exc.close()
        except (HTTPException, OSError, URLError):
            results[component] = False
    return results


def slot(timestamp):
    return timestamp // INTERVAL * INTERVAL


def init(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS samples (
            component TEXT NOT NULL, sampled_at INTEGER NOT NULL,
            success INTEGER NOT NULL CHECK (success IN (0, 1)),
            PRIMARY KEY (component, sampled_at)
        )"""
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS probe_runs (sampled_at INTEGER PRIMARY KEY)"
    )


def add_observations(conn, timestamp, results):
    init(conn)
    conn.executemany(
        "INSERT OR IGNORE INTO samples VALUES (?, ?, ?)",
        [(key, slot(timestamp), success) for key, success in results.items() if key in PATHS],
    )
    conn.execute("INSERT OR IGNORE INTO probe_runs VALUES (?)", (slot(timestamp),))
    cutoff = slot(timestamp) - 90 * 86400
    conn.execute("DELETE FROM samples WHERE sampled_at < ?", (cutoff,))
    conn.execute("DELETE FROM probe_runs WHERE sampled_at < ?", (cutoff,))


def summarize(conn, now):
    cutoff = slot(now)
    tables = {
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('samples', 'probe_runs')"
        )
    }
    last_probe_at = conn.execute(
        "SELECT MAX(sampled_at) FROM probe_runs WHERE sampled_at <= ?", (cutoff,)
    ).fetchone()[0] if "probe_runs" in tables else None
    monitor_state = (
        "unknown" if last_probe_at is None else "fresh" if now - last_probe_at < FRESH_FOR else "stale"
    )
    components = {}
    for key in LABELS:
        windows = {}
        last_at = None
        state = "unknown"
        if key in PATHS:
            recent = conn.execute(
                "SELECT sampled_at, success FROM samples WHERE component = ? AND sampled_at <= ? "
                "ORDER BY sampled_at DESC LIMIT 2",
                (key, cutoff),
            ).fetchall() if "samples" in tables else []
            last_at = recent[0][0] if recent else None
            if len(recent) == 2:
                (newer, latest), (older, previous) = recent
                if (
                    monitor_state == "fresh"
                    and now - newer < FRESH_FOR
                    and newer - older == INTERVAL
                    and latest == previous
                ):
                    state = "operational" if latest else "outage"
            for name, days in WINDOWS.items():
                observed, successful = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(success), 0) FROM samples "
                    "WHERE component = ? AND sampled_at > ? AND sampled_at <= ?",
                    (key, cutoff - days * 86400, cutoff),
                ).fetchone() if "samples" in tables else (0, 0)
                windows[name] = {"scheduled": days * 1440, "observed": observed, "successful": successful}
        components[key] = {"state": state, "last_observed_at": last_at, "windows": windows}
    return {
        "generated_at": now,
        "fresh_for_seconds": FRESH_FOR,
        "monitor": {"state": monitor_state, "last_probe_at": last_probe_at},
        "components": components,
    }


def page(report, locale):
    lang = int(locale == "ru")
    title = ("Neuronych API status", "Статус API Нейроныча")[lang]
    scope = ""
    if report.get("scope") == "local_same_host":
        scope = (
            "Local pilot on the API host. Host outages are not observable; inference is not measured.",
            "Локальный пилот на хосте API. Падение хоста не измеряется; генерация не проверяется.",
        )[lang]
        scope = f"<p><strong>{scope}</strong></p>"
    unknown = STATES["unknown"][lang]
    as_of = datetime.fromtimestamp(report["generated_at"], UTC).strftime("%Y-%m-%d %H:%M UTC")
    rows = []
    monitor = report["monitor"]
    monitor_expiry = (monitor["last_probe_at"] or 0) + FRESH_FOR if monitor["state"] == "fresh" else 0
    monitor_fresh = ("Monitoring up to date", "Мониторинг актуален")[lang]
    monitor_unknown = ("No fresh monitoring samples", "Нет свежих данных мониторинга")[lang]
    for key, data in report["components"].items():
        state = STATES[data["state"]][lang]
        expiry = data["last_observed_at"] + FRESH_FOR if data["state"] != "unknown" else 0
        history = "".join(
            f'<td>{counts["successful"]}/{counts["observed"]} · {counts["observed"]}/{counts["scheduled"]}</td>'
            if counts["observed"] else "<td>—</td>"
            for counts in data["windows"].values()
        ) if data["windows"] else "<td>—</td>" * len(WINDOWS)
        observed = (
            datetime.fromtimestamp(data["last_observed_at"], UTC).strftime("%Y-%m-%d %H:%M UTC")
            if data["last_observed_at"] is not None else "—"
        )
        rows.append(
            f'<tr><th scope="row">{LABELS[key][lang]}</th>'
            f'<td data-until="{expiry}" data-unknown="{unknown}" data-status="{state}">{unknown}</td>'
            f'<td>{observed}</td>{history}</tr>'
        )
    note = (
        "Successful / observed · observed / scheduled one-minute checks. "
        "Missing observations are not uptime. API readiness does not measure inference success.",
        "Успешные / наблюдавшиеся · наблюдавшиеся / запланированные "
        "минутные проверки. "
        "Пропуски не считаются доступностью. "
        "Готовность API не измеряет успешность генераций.",
    )[lang]
    date_label = ("Snapshot", "Снимок")[lang]
    component_label = ("Component", "Компонент")[lang]
    state_label = ("Status", "Статус")[lang]
    measured_label = ("Last measured", "Последняя проверка")[lang]
    windows = (("24 h", "7 d", "30 d", "90 d"), ("24 ч", "7 дн", "30 дн", "90 дн"))[lang]
    headers = "".join(f'<th scope="col">{window}</th>' for window in windows)
    return (
        f'<!doctype html><html lang="{locale}"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{title}</title><link rel="stylesheet" href="status.css">'
        '<script src="freshness.js" defer></script>'
        '<main><nav aria-label="Language"><a href="index.html" lang="en">English</a> · '
        '<a href="ru.html" lang="ru">Русский</a></nav>'
        f'<h1>{title}</h1>{scope}<p>{date_label}: {as_of}</p>'
        f'<p role="status" data-until="{monitor_expiry}" data-unknown="{monitor_unknown}" '
        f'data-status="{monitor_fresh}">{monitor_unknown}</p><p>{note}</p>'
        f'<div class="table"><table><thead><tr><th scope="col">{component_label}</th>'
        f'<th scope="col">{state_label}</th><th scope="col">{measured_label}</th>{headers}</tr></thead><tbody>'
        + "".join(rows)
        + "</tbody></table></div></main></html>"
    )


FRESHNESS_JS = """function expire() {
  const now = Math.floor(Date.now() / 1000);
  document.querySelectorAll('[data-until]').forEach((cell) => {
    const label = now >= Number(cell.dataset.until) ? cell.dataset.unknown : cell.dataset.status;
    if (cell.textContent !== label) cell.textContent = label;
  });
}
expire();
setInterval(expire, 1000);
"""
STATUS_CSS = """body{font:1rem/1.5 system-ui,sans-serif;margin:0;color:#171c28;background:#f6f7fb}
main{max-width:65rem;margin:auto;padding:2rem 1rem}
.table{overflow-x:auto;background:white}table{border-collapse:collapse;width:100%;text-align:left}
th,td{padding:.75rem;border-bottom:1px solid #dfe3eb}td{white-space:nowrap}a{color:#244995}
"""


def write_atomic(dest, content):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            handle.close()
            temp.chmod(0o644)
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("probe", "render"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--store", required=True, type=Path)
        if name == "probe":
            cmd.add_argument("--origin", required=True)
        else:
            cmd.add_argument("--out", required=True, type=Path)
            cmd.add_argument("--local-pilot", action="store_true", help="Label same-host observations; do not publish")
    args = cli.parse_args(argv)
    if args.command == "render" and args.store.resolve().is_relative_to(args.out.resolve()):
        cli.error("The state database must be outside the public directory")
    now = int(time.time())
    if args.command == "probe":
        try:
            observations = probe(args.origin)
        except ValueError:
            cli.error("Invalid HTTPS API origin")
        with closing(sqlite3.connect(args.store)) as conn, conn:
            add_observations(conn, now, observations)
    else:
        database = args.store.resolve()
        connection = (
            sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) if database.exists()
            else sqlite3.connect(":memory:")
        )
        with closing(connection) as conn:
            # One read transaction pins samples and heartbeat to a coherent commit.
            conn.execute("BEGIN")
            report = summarize(conn, now)
        if args.local_pilot:
            report["scope"] = "local_same_host"
        args.out.mkdir(parents=True, exist_ok=True)
        for file, value in {
            "status.json": json.dumps(report, separators=(",", ":")),
            "index.html": page(report, "en"),
            "ru.html": page(report, "ru"),
            "freshness.js": FRESHNESS_JS,
            "status.css": STATUS_CSS,
        }.items():
            write_atomic(args.out / file, value)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
