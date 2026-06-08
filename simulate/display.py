from typing import Any


def section(title: str) -> None:
    line = "=" * len(title)
    print(f"\n{title}\n{line}")


def subsection(title: str) -> None:
    print(f"\n--- {title} ---")


def print_table(headers: list[str], rows: list[list[Any]], widths: list[int] | None = None) -> None:
    if not rows:
        print("(нет данных)")
        return
    if widths is None:
        widths = [max(len(str(h)), max((len(str(r[i])) for r in rows), default=0)) for i, h in enumerate(headers)]
    header_line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    print(header_line)
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print("  ".join(str(row[i]).ljust(widths[i]) for i in range(len(headers))))


def print_metric_row(
    row_idx: int,
    timestamp: str,
    values: dict[str, float],
    triggered: list[dict[str, Any]] | None = None,
    label: str | None = None,
) -> None:
    metrics_str = ", ".join(f"{k}={v}" for k, v in values.items())
    label_str = f" [{label}]" if label else ""
    alert_str = ""
    if triggered:
        types = ", ".join(f"{t['type']} (rule #{t['rule_id']})" for t in triggered)
        alert_str = f"  >>> ALERT: {types}"
    print(f"  [{row_idx:02d}]{label_str} {timestamp}  {metrics_str}{alert_str}")


def print_summary_buckets(buckets: list[dict[str, Any]]) -> None:
    rows = [
        [
            b["bucket"],
            f"{b['min']:.3f}",
            f"{b['max']:.3f}",
            f"{b['avg']:.3f}",
            b["count"],
            f"{b['p95']:.3f}",
        ]
        for b in buckets
    ]
    print_table(["bucket", "min", "max", "avg", "count", "p95"], rows)


def print_correlation(result: dict[str, Any]) -> None:
    metrics = " ↔ ".join(result["metrics"])
    corr = result["correlation"]
    corr_str = f"{corr:.4f}" if corr is not None else "n/a"
    alignment = result.get("alignment", "exact")
    paired = result.get("paired_points")
    bucket = result.get("bucket")
    reason = result.get("reason")
    target_buckets = result.get("target_buckets")

    print(f"  {result['source']}: {metrics} (alignment={alignment})")
    print(f"  период: {result['from']} — {result['to']}")
    if bucket:
        print(f"  bucket: {bucket}", end="")
        if target_buckets is not None:
            print(f" (auto, target={target_buckets})", end="")
        print()
    if paired is not None:
        print(f"  paired_points: {paired}")
    print(f"  корреляция Пирсона: {corr_str}", end="")
    if reason:
        print(f" ({reason})")
    else:
        print()


def print_alerts(alerts: list[dict[str, Any]], *, show_status: bool = False) -> None:
    if not alerts:
        print("  (алертов нет)")
        return
    headers = ["id", "source", "metric", "rule", "value", "triggered_at"]
    if show_status:
        headers.append("status")
    rows = []
    for a in alerts:
        row = [
            a["id"],
            a["source"],
            a["metric"],
            a["rule_type"],
            f"{a['value']:.4f}",
            a["triggered_at"],
        ]
        if show_status:
            row.append(a.get("status", ""))
        rows.append(row)
    print_table(headers, rows)


def print_alert_summary(alerts: list[dict[str, Any]]) -> None:
    if not alerts:
        return
    by_source: dict[str, int] = {}
    by_rule: dict[str, int] = {}
    for a in alerts:
        by_source[a["source"]] = by_source.get(a["source"], 0) + 1
        key = f"{a['rule_type']} ({a['metric']})"
        by_rule[key] = by_rule.get(key, 0) + 1
    print("  всего алертов:", len(alerts))
    for source, count in sorted(by_source.items()):
        print(f"    {source}: {count}")
    for rule, count in sorted(by_rule.items()):
        print(f"    {rule}: {count}")
