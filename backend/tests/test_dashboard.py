"""Tests for the Phase 3 read-only dashboard summary endpoint and port 5185 CORS."""


def test_cors_allows_port_5185_origins(client):
    """Verify CORS allows both localhost:5185 and 127.0.0.1:5185 origins."""
    for origin in ("http://localhost:5185", "http://127.0.0.1:5185"):
        response = client.options(
            "/api/v1/dashboard/summary",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert response.status_code == 200
        assert response.headers.get("access-control-allow-origin") == origin


def test_dashboard_summary_empty_and_real_counts(client, cleanup_scan_ids):
    """Verify dashboard summary reflects real MongoDB data and never treats null risk_score as low risk."""
    baseline = client.get("/api/v1/dashboard/summary")
    assert baseline.status_code == 200
    base_data = baseline.json()
    assert isinstance(base_data["recent_scans"], list)
    assert isinstance(base_data["scan_activity"], list)
    assert isinstance(base_data["input_type_breakdown"], list)

    payloads = [
        {"input_type": "document", "original_filename": "queued_doc.pdf", "status": "queued"},
        {
            "input_type": "text",
            "original_filename": "low_sample.txt",
            "status": "completed",
            "risk_score": 14.0,
        },
        {
            "input_type": "image",
            "original_filename": "med_sample.png",
            "status": "completed",
            "risk_score": 45.0,
        },
        {
            "input_type": "qr",
            "original_filename": "high_qr.png",
            "status": "completed",
            "risk_score": 82.5,
        },
    ]

    for payload in payloads:
        resp = client.post("/api/v1/scans", json=payload)
        assert resp.status_code == 201
        cleanup_scan_ids.append(resp.json()["scan_id"])

    after = client.get("/api/v1/dashboard/summary")
    assert after.status_code == 200
    data = after.json()

    assert data["total_scans"] == base_data["total_scans"] + 4
    assert data["low_risk"] == base_data["low_risk"] + 1
    assert data["medium_risk"] == base_data["medium_risk"] + 1
    assert data["high_risk"] == base_data["high_risk"] + 1
    assert data["unscored_scans"] == base_data["unscored_scans"] + 1
    assert len(data["recent_scans"]) >= 4
    assert all("_id" not in item for item in data["recent_scans"])
    assert len(data["scan_activity"]) >= 1
    assert sum(point["count"] for point in data["input_type_breakdown"]) == data["total_scans"]
