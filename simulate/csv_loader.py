import csv
from pathlib import Path


def load_metrics_csv(path: Path) -> tuple[list[str], list[dict[str, float]]]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError(f"CSV {path} has no header")
        metrics = list(reader.fieldnames)
        rows: list[dict[str, float]] = []
        for line_no, row in enumerate(reader, start=2):
            parsed: dict[str, float] = {}
            for metric in metrics:
                raw = row.get(metric, "").strip()
                if not raw:
                    continue
                try:
                    parsed[metric] = float(raw)
                except ValueError as exc:
                    raise ValueError(f"{path}:{line_no}: invalid float for {metric}: {raw}") from exc
            if not parsed:
                raise ValueError(f"{path}:{line_no}: row has no metric values")
            rows.append(parsed)
        return metrics, rows
