from datetime import datetime, timedelta, timezone

import pytest


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def setup_source_metric(client, source="svc", metric="latency_ms"):
    client.post("/sources", json={"name": source})
    client.post("/metrics", json={"name": metric})


def test_post_data_rejects_future_timestamp(client):
    setup_source_metric(client)
    future = (utc_now() + timedelta(hours=1)).isoformat()
    response = client.post(
        "/data",
        json={"source": "svc", "metric": "latency_ms", "value": 10.0, "timestamp": future},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "future_timestamp"


def test_post_data_batch_partial_accept(client):
    setup_source_metric(client)
    now = utc_now()
    past = (now - timedelta(minutes=5)).isoformat()
    future = (now + timedelta(hours=1)).isoformat()
    response = client.post(
        "/data/batch",
        json={
            "points": [
                {"source": "svc", "metric": "latency_ms", "value": 1.0, "timestamp": past},
                {"source": "svc", "metric": "latency_ms", "value": 2.0, "timestamp": future},
                {"source": "svc", "metric": "latency_ms", "value": 3.0, "timestamp": past},
            ]
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 2
    assert body["skipped"] == 1
    assert body["skipped_details"][0]["reason"] == "future_timestamp"


def test_post_check_rejects_stale_timestamp(client):
    setup_source_metric(client)
    t1 = utc_now() - timedelta(minutes=10)
    t2 = utc_now() - timedelta(minutes=5)
    t0 = utc_now() - timedelta(minutes=15)

    client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 1.0, "timestamp": t1.isoformat()},
    )
    client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 2.0, "timestamp": t2.isoformat()},
    )
    response = client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 0.5, "timestamp": t0.isoformat()},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "stale_timestamp"


def test_threshold_rule_triggers_alert(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "threshold",
            "params": {"operator": "gt", "value": 100},
        },
    )
    ts = utc_now().isoformat()
    response = client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 150.0, "timestamp": ts},
    )
    assert response.status_code == 200
    assert len(response.json()["triggered"]) == 1

    alerts = client.get("/alerts", params={"source": "svc", "status": "open"}).json()
    assert len(alerts) == 1
    assert alerts[0]["value"] == 150.0


def test_threshold_alert_resolves_on_normal_value(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "threshold",
            "params": {"operator": "gt", "value": 100},
        },
    )
    t1 = (utc_now() - timedelta(minutes=2)).isoformat()
    t2 = (utc_now() - timedelta(minutes=1)).isoformat()
    client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 150.0, "timestamp": t1},
    )
    client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 50.0, "timestamp": t2},
    )

    open_alerts = client.get("/alerts", params={"source": "svc", "status": "open"}).json()
    assert open_alerts == []

    all_alerts = client.get("/alerts", params={"source": "svc"}).json()
    assert len(all_alerts) == 2
    assert all_alerts[0]["status"] == "open"
    assert all_alerts[0]["value"] == 150.0
    assert all_alerts[1]["status"] == "resolved"
    assert all_alerts[1]["value"] == 50.0


def test_threshold_no_duplicate_open_alerts(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "threshold",
            "params": {"operator": "gt", "value": 100},
        },
    )
    base = utc_now() - timedelta(minutes=10)
    alert_id = None
    for i, value in enumerate([150.0, 160.0, 170.0]):
        response = client.post(
            "/check",
            json={
                "source": "svc",
                "metric": "latency_ms",
                "value": value,
                "timestamp": (base + timedelta(minutes=i)).isoformat(),
            },
        )
        assert len(response.json()["triggered"]) == 1
        if alert_id is None:
            alert_id = response.json()["triggered"][0]["alert_id"]
        else:
            assert response.json()["triggered"][0]["alert_id"] == alert_id

    open_alerts = client.get("/alerts", params={"source": "svc", "status": "open"}).json()
    assert len(open_alerts) == 1
    assert open_alerts[0]["value"] == 150.0


def test_threshold_reopens_after_resolve(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "threshold",
            "params": {"operator": "gt", "value": 100},
        },
    )
    base = utc_now() - timedelta(minutes=10)
    client.post(
        "/check",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "value": 150.0,
            "timestamp": (base + timedelta(minutes=1)).isoformat(),
        },
    )
    client.post(
        "/check",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "value": 50.0,
            "timestamp": (base + timedelta(minutes=2)).isoformat(),
        },
    )
    response = client.post(
        "/check",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "value": 200.0,
            "timestamp": (base + timedelta(minutes=3)).isoformat(),
        },
    )
    assert len(response.json()["triggered"]) == 1

    all_alerts = client.get("/alerts", params={"source": "svc"}).json()
    assert len(all_alerts) == 3
    assert all_alerts[0]["status"] == "open"
    assert all_alerts[0]["value"] == 150.0
    assert all_alerts[1]["status"] == "resolved"
    assert all_alerts[1]["value"] == 50.0
    assert all_alerts[2]["status"] == "open"
    assert all_alerts[2]["value"] == 200.0

    open_alerts = client.get("/alerts", params={"source": "svc", "status": "open"}).json()
    assert len(open_alerts) == 1


def test_rate_of_change_rule(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "rate_of_change",
            "params": {"max_change_percent": 50},
        },
    )
    t1 = (utc_now() - timedelta(minutes=2)).isoformat()
    t2 = (utc_now() - timedelta(minutes=1)).isoformat()
    client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 100.0, "timestamp": t1},
    )
    response = client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 200.0, "timestamp": t2},
    )
    assert len(response.json()["triggered"]) == 1


def test_z_score_skipped_with_insufficient_data(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "z-score",
            "params": {"window": 5, "threshold": 2.0},
        },
    )
    ts = utc_now().isoformat()
    response = client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 999.0, "timestamp": ts},
    )
    assert response.json()["triggered"] == []


def test_z_score_triggers_with_enough_data(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "z-score",
            "params": {"window": 3, "threshold": 1.0},
        },
    )
    base = utc_now() - timedelta(minutes=10)
    for i, value in enumerate([10.0, 10.0, 10.0]):
        client.post(
            "/check",
            json={
                "source": "svc",
                "metric": "latency_ms",
                "value": value,
                "timestamp": (base + timedelta(minutes=i)).isoformat(),
            },
        )
    response = client.post(
        "/check",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "value": 100.0,
            "timestamp": (base + timedelta(minutes=4)).isoformat(),
        },
    )
    assert len(response.json()["triggered"]) == 1


def test_analytics_summary(client):
    setup_source_metric(client)
    base = utc_now() - timedelta(hours=2)
    for i in range(3):
        client.post(
            "/data",
            json={
                "source": "svc",
                "metric": "latency_ms",
                "value": float(10 + i * 5),
                "timestamp": (base + timedelta(minutes=i * 30)).isoformat(),
            },
        )
    response = client.get(
        "/analytics/summary",
        params={
            "source": "svc",
            "metric": "latency_ms",
            "from": (base - timedelta(hours=1)).isoformat(),
            "to": (base + timedelta(hours=3)).isoformat(),
            "bucket": "1h",
        },
    )
    assert response.status_code == 200
    buckets = response.json()
    assert len(buckets) >= 1
    assert buckets[0]["count"] >= 1
    assert "p95" in buckets[0]


def test_rule_rejects_invalid_params(client):
    setup_source_metric(client)
    response = client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "z-score",
            "params": {"window": 0, "threshold": 3.0},
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_rule_params"


def test_analytics_rejects_zero_bucket(client):
    setup_source_metric(client)
    base = utc_now() - timedelta(hours=1)
    response = client.get(
        "/analytics/summary",
        params={
            "source": "svc",
            "metric": "latency_ms",
            "from": base.isoformat(),
            "to": utc_now().isoformat(),
            "bucket": "0h",
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_bucket"


def test_rejects_nan_value(client):
    from pydantic import ValidationError

    from app.schemas import DataPointCreate

    setup_source_metric(client)
    with pytest.raises(ValidationError):
        DataPointCreate(
            source="svc",
            metric="latency_ms",
            value=float("nan"),
            timestamp=utc_now(),
        )


def test_rejects_invalid_time_range(client):
    setup_source_metric(client)
    base = utc_now()
    response = client.get(
        "/data",
        params={
            "source": "svc",
            "metric": "latency_ms",
            "from": (base + timedelta(hours=1)).isoformat(),
            "to": base.isoformat(),
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_time_range"


def test_check_idempotent_same_timestamp(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "threshold",
            "params": {"operator": "gt", "value": 100},
        },
    )
    ts = (utc_now() - timedelta(minutes=1)).isoformat()
    payload = {"source": "svc", "metric": "latency_ms", "value": 150.0, "timestamp": ts}
    first = client.post("/check", json=payload)
    second = client.post("/check", json=payload)
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["triggered"][0]["alert_id"] == second.json()["triggered"][0]["alert_id"]

    data = client.get(
        "/data",
        params={
            "source": "svc",
            "metric": "latency_ms",
            "from": (utc_now() - timedelta(hours=1)).isoformat(),
            "to": utc_now().isoformat(),
        },
    ).json()
    assert len(data) == 1


def test_rate_of_change_exact_threshold_does_not_trigger(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "rate_of_change",
            "params": {"max_change_percent": 50},
        },
    )
    t1 = (utc_now() - timedelta(minutes=2)).isoformat()
    t2 = (utc_now() - timedelta(minutes=1)).isoformat()
    client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 100.0, "timestamp": t1},
    )
    response = client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 150.0, "timestamp": t2},
    )
    assert response.json()["triggered"] == []


def test_alerts_include_active_field(client):
    setup_source_metric(client)
    client.post(
        "/rules",
        json={
            "source": "svc",
            "metric": "latency_ms",
            "type": "threshold",
            "params": {"operator": "gt", "value": 100},
        },
    )
    t1 = (utc_now() - timedelta(minutes=2)).isoformat()
    t2 = (utc_now() - timedelta(minutes=1)).isoformat()
    client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 150.0, "timestamp": t1},
    )
    client.post(
        "/check",
        json={"source": "svc", "metric": "latency_ms", "value": 50.0, "timestamp": t2},
    )
    alerts = client.get("/alerts", params={"source": "svc"}).json()
    assert alerts[0]["status"] == "open"
    assert alerts[0]["active"] is False
    assert alerts[1]["status"] == "resolved"
    assert alerts[1]["active"] is False

    open_alerts = client.get("/alerts", params={"source": "svc", "status": "open"}).json()
    assert open_alerts == []


def test_alerts_reject_invalid_status(client):
    setup_source_metric(client)
    response = client.get("/alerts", params={"source": "svc", "status": "foo"})
    assert response.status_code == 422


def setup_source_two_metrics(client, source="svc", metrics=("latency_ms", "error_rate")):
    client.post("/sources", json={"name": source})
    for metric in metrics:
        client.post("/metrics", json={"name": metric})


def _correlation_params(source, base, hours=3, **extra):
    params = {
        "source": source,
        "metrics": "latency_ms,error_rate",
        "from": (base - timedelta(hours=1)).isoformat(),
        "to": (base + timedelta(hours=hours)).isoformat(),
    }
    params.update(extra)
    return params


def test_correlation_exact_default(client):
    setup_source_two_metrics(client)
    base = utc_now() - timedelta(hours=2)
    for i in range(5):
        ts = (base + timedelta(minutes=i * 10)).isoformat()
        client.post(
            "/data",
            json={"source": "svc", "metric": "latency_ms", "value": float(100 + i * 10), "timestamp": ts},
        )
        client.post(
            "/data",
            json={"source": "svc", "metric": "error_rate", "value": float(0.01 + i * 0.01), "timestamp": ts},
        )
    response = client.get("/analytics/correlations", params=_correlation_params("svc", base))
    assert response.status_code == 200
    body = response.json()
    assert body["alignment"] == "exact"
    assert body["paired_points"] == 5
    assert body["correlation"] is not None
    assert body["correlation"] > 0.9
    assert body["reason"] is None
    assert body["bucket"] is None


def test_correlation_exact_null_misaligned(client):
    setup_source_two_metrics(client)
    base = utc_now() - timedelta(hours=2)
    client.post(
        "/data",
        json={"source": "svc", "metric": "latency_ms", "value": 100.0, "timestamp": base.isoformat()},
    )
    client.post(
        "/data",
        json={
            "source": "svc",
            "metric": "error_rate",
            "value": 0.05,
            "timestamp": (base + timedelta(minutes=10)).isoformat(),
        },
    )
    response = client.get("/analytics/correlations", params=_correlation_params("svc", base))
    body = response.json()
    assert body["correlation"] is None
    assert body["paired_points"] == 0
    assert body["reason"] == "insufficient_pairs"


def test_correlation_bucket_misaligned(client):
    setup_source_two_metrics(client)
    base = utc_now() - timedelta(hours=2)
    for i in range(6):
        latency_ts = base + timedelta(minutes=i * 30)
        error_ts = base + timedelta(minutes=i * 30 + 5)
        client.post(
            "/data",
            json={
                "source": "svc",
                "metric": "latency_ms",
                "value": float(100 + i * 20),
                "timestamp": latency_ts.isoformat(),
            },
        )
        client.post(
            "/data",
            json={
                "source": "svc",
                "metric": "error_rate",
                "value": float(0.01 + i * 0.02),
                "timestamp": error_ts.isoformat(),
            },
        )
    response = client.get(
        "/analytics/correlations",
        params=_correlation_params("svc", base, alignment="bucket", bucket="1h"),
    )
    body = response.json()
    assert body["alignment"] == "bucket"
    assert body["bucket"] == "1h"
    assert body["paired_points"] >= 2
    assert body["correlation"] is not None
    assert body["correlation"] > 0.9


def test_correlation_auto_bucket(client):
    setup_source_two_metrics(client)
    base = utc_now() - timedelta(hours=12)
    for i in range(20):
        ts = (base + timedelta(minutes=i * 30)).isoformat()
        client.post(
            "/data",
            json={"source": "svc", "metric": "latency_ms", "value": float(100 + i), "timestamp": ts},
        )
        client.post(
            "/data",
            json={"source": "svc", "metric": "error_rate", "value": float(0.01 + i * 0.001), "timestamp": ts},
        )
    response = client.get(
        "/analytics/correlations",
        params=_correlation_params("svc", base, hours=12, alignment="bucket"),
    )
    body = response.json()
    assert body["alignment"] == "bucket"
    assert body["bucket"] is not None
    assert body["target_buckets"] == 100
    assert body["paired_points"] >= 2


def test_correlation_explicit_bucket(client):
    setup_source_two_metrics(client)
    base = utc_now() - timedelta(hours=1)
    ts = base.isoformat()
    client.post("/data", json={"source": "svc", "metric": "latency_ms", "value": 100.0, "timestamp": ts})
    client.post("/data", json={"source": "svc", "metric": "error_rate", "value": 0.05, "timestamp": ts})
    response = client.get(
        "/analytics/correlations",
        params=_correlation_params("svc", base, alignment="bucket", bucket="1h"),
    )
    body = response.json()
    assert body["bucket"] == "1h"
    assert body["target_buckets"] is None


def test_correlation_zero_variance(client):
    setup_source_two_metrics(client)
    base = utc_now() - timedelta(hours=1)
    for i in range(3):
        ts = (base + timedelta(minutes=i * 5)).isoformat()
        client.post("/data", json={"source": "svc", "metric": "latency_ms", "value": 42.0, "timestamp": ts})
        client.post("/data", json={"source": "svc", "metric": "error_rate", "value": 0.05, "timestamp": ts})
    response = client.get("/analytics/correlations", params=_correlation_params("svc", base))
    body = response.json()
    assert body["correlation"] is None
    assert body["reason"] == "zero_variance"
    assert body["paired_points"] == 3


def test_correlation_invalid_alignment(client):
    setup_source_two_metrics(client)
    base = utc_now() - timedelta(hours=1)
    response = client.get(
        "/analytics/correlations",
        params=_correlation_params("svc", base, alignment="asof"),
    )
    assert response.status_code == 422
