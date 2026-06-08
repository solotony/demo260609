from datetime import datetime
from typing import Any

import httpx


class ApiClient:
    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)

    def close(self) -> None:
        self._client.close()

    def health(self) -> dict[str, str]:
        response = self._client.get("/health")
        response.raise_for_status()
        return response.json()

    def create_source(self, name: str) -> dict[str, Any] | None:
        response = self._client.post("/sources", json={"name": name})
        if response.status_code == 409:
            return None
        response.raise_for_status()
        return response.json()

    def create_metric(self, name: str) -> dict[str, Any] | None:
        response = self._client.post("/metrics", json={"name": name})
        if response.status_code == 409:
            return None
        response.raise_for_status()
        return response.json()

    def create_rule(
        self,
        source: str,
        metric: str,
        rule_type: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        response = self._client.post(
            "/rules",
            json={"source": source, "metric": metric, "type": rule_type, "params": params},
        )
        response.raise_for_status()
        return response.json()

    def post_data_batch(self, points: list[dict[str, Any]]) -> dict[str, Any]:
        response = self._client.post("/data/batch", json={"points": points})
        response.raise_for_status()
        return response.json()

    def check(self, source: str, metric: str, value: float, timestamp: datetime) -> dict[str, Any]:
        response = self._client.post(
            "/check",
            json={
                "source": source,
                "metric": metric,
                "value": value,
                "timestamp": timestamp.isoformat(),
            },
        )
        response.raise_for_status()
        return response.json()

    def list_rules(self, source: str) -> list[dict[str, Any]]:
        response = self._client.get("/rules", params={"source": source})
        response.raise_for_status()
        return response.json()

    def list_data(
        self,
        source: str,
        metric: str,
        from_ts: datetime,
        to_ts: datetime,
    ) -> list[dict[str, Any]]:
        response = self._client.get(
            "/data",
            params={
                "source": source,
                "metric": metric,
                "from": from_ts.isoformat(),
                "to": to_ts.isoformat(),
            },
        )
        response.raise_for_status()
        return response.json()

    def list_alerts(
        self,
        source: str | None = None,
        status: str | None = None,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {}
        if source:
            params["source"] = source
        if status:
            params["status"] = status
        if from_ts:
            params["from"] = from_ts.isoformat()
        if to_ts:
            params["to"] = to_ts.isoformat()
        response = self._client.get("/alerts", params=params)
        response.raise_for_status()
        return response.json()

    def analytics_summary(
        self,
        source: str,
        metric: str,
        from_ts: datetime,
        to_ts: datetime,
        bucket: str,
    ) -> list[dict[str, Any]]:
        response = self._client.get(
            "/analytics/summary",
            params={
                "source": source,
                "metric": metric,
                "from": from_ts.isoformat(),
                "to": to_ts.isoformat(),
                "bucket": bucket,
            },
        )
        response.raise_for_status()
        return response.json()

    def analytics_correlations(
        self,
        source: str,
        metrics: list[str],
        from_ts: datetime,
        to_ts: datetime,
        *,
        alignment: str = "exact",
        bucket: str | None = None,
        target_buckets: int = 100,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "source": source,
            "metrics": ",".join(metrics),
            "from": from_ts.isoformat(),
            "to": to_ts.isoformat(),
            "alignment": alignment,
            "target_buckets": target_buckets,
        }
        if bucket is not None:
            params["bucket"] = bucket
        response = self._client.get(
            "/analytics/correlations",
            params=params,
        )
        response.raise_for_status()
        return response.json()
