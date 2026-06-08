"""Симулятор отправки метрик в Anomaly Detection Service."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from simulate.api_client import ApiClient
from simulate.csv_loader import load_metrics_csv
from simulate.display import (
    print_alert_summary,
    print_alerts,
    print_correlation,
    print_metric_row,
    print_summary_buckets,
    section,
    subsection,
)

SIMULATE_DIR = Path(__file__).resolve().parent


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def parse_timestamp(raw: str) -> datetime:
    return ensure_utc(datetime.fromisoformat(raw.replace("Z", "+00:00")))


def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _rule_exists(existing: list[dict], metric: str, rule_type: str, params: dict) -> bool:
    for rule in existing:
        if rule["metric"] == metric and rule["type"] == rule_type and rule["params"] == params:
            return True
    return False


def setup_entities(client: ApiClient, config: dict) -> None:
    subsection("Регистрация метрик")
    for metric in config["metrics"]:
        created = client.create_metric(metric)
        if created:
            print(f"  metric: {created['name']} (id={created['id']})")
        else:
            print(f"  metric: {metric} (уже существует)")

    for source_cfg in config["sources"]:
        subsection(f"Источник: {source_cfg['name']}")
        created = client.create_source(source_cfg["name"])
        if created:
            print(f"  source: {created['name']} (id={created['id']})")
        else:
            print(f"  source: {source_cfg['name']} (уже существует)")

        existing_rules = client.list_rules(source_cfg["name"])
        for rule in source_cfg.get("rules", []):
            if _rule_exists(existing_rules, rule["metric"], rule["type"], rule["params"]):
                print(
                    f"  rule: {rule['type']} on {rule['metric']} {rule['params']} (уже существует)"
                )
                continue
            created_rule = client.create_rule(
                source=source_cfg["name"],
                metric=rule["metric"],
                rule_type=rule["type"],
                params=rule["params"],
            )
            desc = rule.get("description", "")
            print(
                f"  rule #{created_rule['id']}: {rule['type']} "
                f"on {rule['metric']} {rule['params']}"
                + (f" — {desc}" if desc else "")
            )


def build_preload_points(
    source: str,
    rows: list[dict[str, float]],
    start: datetime,
    interval: timedelta,
) -> list[dict]:
    points: list[dict] = []
    for i, row in enumerate(rows):
        ts = start + interval * i
        for metric, value in row.items():
            points.append(
                {
                    "source": source,
                    "metric": metric,
                    "value": value,
                    "timestamp": ts.isoformat(),
                }
            )
    return points


def upload_preload(
    client: ApiClient,
    source_cfg: dict,
    metrics: list[str],
    now: datetime,
) -> tuple[datetime, datetime]:
    csv_path = SIMULATE_DIR / source_cfg["preload_csv"]
    _, rows = load_metrics_csv(csv_path)

    interval = timedelta(minutes=source_cfg["preload_interval_minutes"])
    start = now - timedelta(hours=source_cfg["preload_start_offset_hours"])
    end = start + interval * (len(rows) - 1)

    points = build_preload_points(source_cfg["name"], rows, start, interval)

    subsection(f"Предзагрузка /data/batch — {source_cfg['name']}")
    print(f"  файл: {csv_path.name}, строк: {len(rows)}, точек: {len(points)}")
    print(f"  период: {start.isoformat()} — {end.isoformat()}")

    batch_size = 1000
    total_accepted = 0
    total_skipped = 0
    for offset in range(0, len(points), batch_size):
        chunk = points[offset : offset + batch_size]
        result = client.post_data_batch(chunk)
        total_accepted += result["accepted"]
        total_skipped += result["skipped"]

    print(f"  принято: {total_accepted}, пропущено: {total_skipped}")
    return start, end


def _latest_timestamp(
    client: ApiClient,
    source: str,
    metrics: list[str],
    since: datetime,
    until: datetime,
) -> datetime | None:
    latest: datetime | None = None
    for metric in metrics:
        points = client.list_data(source, metric, since, until)
        for point in points:
            ts = parse_timestamp(point["timestamp"])
            if latest is None or ts > latest:
                latest = ts
    return latest


def send_live_checks(
    client: ApiClient,
    source_cfg: dict,
    metrics: list[str],
    preload_end: datetime,
    now: datetime,
) -> None:
    csv_path = SIMULATE_DIR / source_cfg["live_csv"]
    _, all_rows = load_metrics_csv(csv_path)
    if not all_rows:
        return

    interval = timedelta(seconds=source_cfg["live_interval_seconds"])
    now = utc_now()
    lookback = now - timedelta(hours=24)
    last_ts = _latest_timestamp(client, source_cfg["name"], metrics, lookback, now)

    if last_ts is not None:
        earliest = last_ts + interval
    else:
        earliest = preload_end + interval

    subsection(f"Живые данные /check — {source_cfg['name']}")
    print(f"  файл: {csv_path.name}, строк: {len(all_rows)}")

    if earliest > now:
        print(
            f"  пропуск: earliest live timestamp ({earliest.isoformat()}) "
            f"> now ({now.isoformat()})"
        )
        return

    max_rows = int((now - earliest).total_seconds() // interval.total_seconds()) + 1
    if max_rows < 1:
        print("  пропуск: недостаточно времени между preload и now для live данных")
        return

    rows = all_rows[: min(len(all_rows), max_rows)]
    if len(rows) < len(all_rows):
        print(f"  предупреждение: отправлено {len(rows)} из {len(all_rows)} строк (окно до now)")

    live_start = earliest
    live_end = live_start + interval * (len(rows) - 1)
    print(f"  период: {live_start.isoformat()} — {live_end.isoformat()}")

    all_triggered: list[dict] = []
    for i, row in enumerate(rows):
        ts = min(live_start + interval * i, now)
        row_triggered: list[dict] = []
        for metric, value in row.items():
            result = client.check(source_cfg["name"], metric, value, ts)
            row_triggered.extend(result["triggered"])
        all_triggered.extend(row_triggered)
        labels = source_cfg.get("live_labels")
        label = labels[i] if labels and i < len(labels) else None
        print_metric_row(i + 1, ts.isoformat(), row, row_triggered or None, label=label)

    print(f"  всего сработавших правил: {len(all_triggered)}")


def show_analytics(
    client: ApiClient,
    config: dict,
    period_start: datetime,
    period_end: datetime,
) -> None:
    section("Analytics /summary")
    for item in config["analytics"]["summary"]:
        buckets = client.analytics_summary(
            source=item["source"],
            metric=item["metric"],
            from_ts=period_start,
            to_ts=period_end,
            bucket=item["bucket"],
        )
        subsection(f"{item['source']} / {item['metric']} (bucket={item['bucket']})")
        print_summary_buckets(buckets)

    section("Analytics /correlations")
    for item in config["analytics"]["correlations"]:
        alignments = item.get("alignments", ["exact"])
        for alignment in alignments:
            result = client.analytics_correlations(
                source=item["source"],
                metrics=item["metrics"],
                from_ts=period_start,
                to_ts=period_end,
                alignment=alignment,
                bucket=item.get("bucket"),
                target_buckets=item.get("target_buckets", 100),
            )
            print_correlation(result)


def show_alerts(client: ApiClient, config: dict, period_start: datetime, period_end: datetime) -> None:
    section("История алертов")
    all_alerts: list[dict] = []
    for source_cfg in config["sources"]:
        alerts = client.list_alerts(
            source=source_cfg["name"],
            from_ts=period_start,
            to_ts=period_end,
        )
        all_alerts.extend(alerts)
        subsection(source_cfg["name"])
        if alerts:
            print_alerts(alerts, show_status=True)
        else:
            print("  (алертов нет)")

    subsection("Сводка")
    print_alert_summary(all_alerts)

    threshold_alerts = [a for a in all_alerts if a["rule_type"] == "threshold"]
    if threshold_alerts:
        print(f"  threshold срабатываний: {len(threshold_alerts)}")
        for i, a in enumerate(threshold_alerts, start=1):
            print(
                f"    #{i} id={a['id']} {a['source']}/{a['metric']} "
                f"value={a['value']:.1f} @ {a['triggered_at']}"
            )


def run(config_path: Path, base_url: str | None, skip_live: bool) -> int:
    config = load_config(config_path)
    url = base_url or config.get("base_url", "http://127.0.0.1:8000")
    metrics = config["metrics"]
    now = utc_now()

    section("Anomaly Detection Simulator")
    print(f"  API: {url}")
    print(f"  config: {config_path}")
    print(f"  now (UTC): {now.isoformat()}")

    client = ApiClient(url)
    try:
        health = client.health()
        print(f"  health: {health}")

        section("Setup")
        setup_entities(client, config)

        period_start = now
        period_end = now

        section("Загрузка данных")
        for source_cfg in config["sources"]:
            start, end = upload_preload(client, source_cfg, metrics, now)
            period_start = min(period_start, start)
            period_end = max(period_end, end)

            if not skip_live:
                send_live_checks(client, source_cfg, metrics, end, now)
                period_end = max(period_end, now)

        show_analytics(client, config, period_start, period_end)
        show_alerts(client, config, period_start, period_end)

        section("Готово")
        return 0
    except httpx.HTTPStatusError as exc:
        print(f"\nHTTP error {exc.response.status_code}: {exc.response.text}", file=sys.stderr)
        return 1
    except httpx.ConnectError:
        print(f"\nНе удалось подключиться к {url}. Запустите API: uvicorn app.main:app --reload", file=sys.stderr)
        return 1
    finally:
        client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Симулятор метрик для Anomaly Detection Service")
    parser.add_argument(
        "--config",
        type=Path,
        default=SIMULATE_DIR / "config.json",
        help="Путь к config.json",
    )
    parser.add_argument("--base-url", help="URL API (перекрывает config)")
    parser.add_argument(
        "--skip-live",
        action="store_true",
        help="Только предзагрузка /data, без /check",
    )
    args = parser.parse_args()
    raise SystemExit(run(args.config, args.base_url, args.skip_live))


if __name__ == "__main__":
    main()
