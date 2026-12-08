"""FastAPI endpoint, CORS, validation, and error-handling tests."""

from app.routes import health as health_route


def test_health_endpoint_connected(client):
    """Verify health endpoint reports healthy status when MongoDB is connected."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["application"] == "TrustMatrix AI"
    assert payload["status"] == "healthy"
    assert payload["database"] == "connected"
    assert payload["version"] == "0.2.0"


def test_health_endpoint_disconnected(client, monkeypatch):
    """Verify health endpoint returns 503 when MongoDB verification fails."""
    monkeypatch.setattr(health_route, "verify_mongodb_connection", lambda: False)
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "unhealthy"
    assert payload["database"] == "disconnected"


def test_cors_preflight_allows_frontend_origin(client):
    """Verify CORS allows requests from http://localhost:5173."""
    response = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_scan_crud_endpoints(client, cleanup_scan_ids):
    """Test POST, GET list, GET one, PATCH, and DELETE scan endpoints end to end."""
    create_resp = client.post(
        "/api/v1/scans",
        json={
            "input_type": "image",
            "original_filename": "sample_receipt.png",
            "status": "queued",
            "risk_score": 12.0,
            "confidence_level": "low",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert "_id" not in created
    scan_id = created["scan_id"]
    cleanup_scan_ids.append(scan_id)

    assert created["input_type"] == "image"
    assert created["original_filename"] == "sample_receipt.png"
    assert created["status"] == "queued"
    assert created["risk_score"] == 12.0

    list_resp = client.get("/api/v1/scans")
    assert list_resp.status_code == 200
    list_data = list_resp.json()
    assert any(item["scan_id"] == scan_id for item in list_data["scans"])

    get_resp = client.get(f"/api/v1/scans/{scan_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["scan_id"] == scan_id

    patch_resp = client.patch(
        f"/api/v1/scans/{scan_id}",
        json={
            "status": "processing",
            "risk_score": 45.5,
            "confidence_level": "medium",
        },
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.json()
    assert "_id" not in updated
    assert updated["status"] == "processing"
    assert updated["risk_score"] == 45.5
    assert updated["confidence_level"] == "medium"

    delete_resp = client.delete(f"/api/v1/scans/{scan_id}")
    assert delete_resp.status_code == 200
    assert delete_resp.json()["scan_id"] == scan_id

    missing_after_delete = client.get(f"/api/v1/scans/{scan_id}")
    assert missing_after_delete.status_code == 404


def test_scan_validation_and_not_found_errors(client, cleanup_scan_ids):
    """Verify strict validation and 404 handling on invalid inputs and unknown IDs."""
    unknown_id = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"/api/v1/scans/{unknown_id}").status_code == 404
    assert (
        client.patch(f"/api/v1/scans/{unknown_id}", json={"status": "failed"}).status_code
        == 404
    )
    assert client.delete(f"/api/v1/scans/{unknown_id}").status_code == 404

    # Invalid input_type
    assert (
        client.post("/api/v1/scans", json={"input_type": "audio"}).status_code == 422
    )
    # Invalid status
    assert (
        client.post(
            "/api/v1/scans", json={"input_type": "text", "status": "paused"}
        ).status_code
        == 422
    )
    # Invalid risk_score out of range
    assert (
        client.post(
            "/api/v1/scans", json={"input_type": "text", "risk_score": 105}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/scans", json={"input_type": "text", "risk_score": -1}
        ).status_code
        == 422
    )
    # Arbitrary extra field rejected
    assert (
        client.post(
            "/api/v1/scans", json={"input_type": "text", "_id": "evil"}
        ).status_code
        == 422
    )

    # Create valid scan and test empty PATCH & arbitrary PATCH field rejection
    created = client.post("/api/v1/scans", json={"input_type": "qr"}).json()
    scan_id = created["scan_id"]
    cleanup_scan_ids.append(scan_id)

    assert client.patch(f"/api/v1/scans/{scan_id}", json={}).status_code == 422
    assert (
        client.patch(
            f"/api/v1/scans/{scan_id}", json={"arbitrary_field": "hacked"}
        ).status_code
        == 422
    )
