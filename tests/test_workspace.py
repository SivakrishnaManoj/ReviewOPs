import json
from contextlib import contextmanager
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from reviewops.api import app
from reviewops.config import get_settings
from reviewops.workspace import get_connection


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in ("DATABASE_URL", "DEMO_API_KEY", "GEMINI_API_KEY", "MOONSHOT_API_KEY", "APP_ENV"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    app.dependency_overrides.clear()


def test_frontend_assets_and_security_headers():
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "The voice of your customers" in response.text
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        for asset in ("app.js", "demo.js", "style.css"):
            assert client.get("/assets/" + asset).status_code == 200
        assert client.get("/assets/../../.env").status_code == 404


def test_hosted_reads_and_writes_fail_closed_without_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    with TestClient(app) as client:
        assert client.get("/api/v1/configuration").status_code == 503
        assert client.get("/api/v1/products").status_code == 503
        assert client.get("/").status_code == 200


def test_configuration_never_exposes_model_secret(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "model-secret")
    with TestClient(app) as client:
        response = client.get("/api/v1/configuration")
        assert response.json()["model_configured"]
        assert "model-secret" not in response.text
        assert response.headers["cache-control"] == "no-store"


def test_body_limit_applies_before_parsing():
    with TestClient(app) as client:
        response = client.post("/api/v1/imports", content=b"x" * (2 * 1024 * 1024 + 1))
        assert response.status_code == 413


def test_missing_database_and_invalid_import_are_explicit():
    with TestClient(app) as client:
        assert client.get("/api/v1/runs").status_code == 503
        assert client.get("/api/v1/products").status_code == 503
        app.dependency_overrides[get_connection] = lambda: Mock()
        assert (
            client.post("/api/v1/imports", json={"category": "../bad", "records": []}).status_code
            == 422
        )


def test_run_closes_database_before_model_and_persists_only_validated_report(monkeypatch):
    from reviewops import workspace

    events, connection = [], Mock()

    @contextmanager
    def database():
        events.append("open")
        yield connection
        events.append("close")

    report = Mock()
    report.investigation_id = "test"
    report.model_dump.return_value = {"investigation_id": "test"}

    def investigate(*args):
        assert events == ["open", "close"]
        events.append("model")
        return report

    monkeypatch.setattr(workspace, "database", database)
    monkeypatch.setattr(workspace, "investigate", investigate)
    request = workspace.InvestigationRequest(
        product_ids=["B000000001"], date_from="2023-01-01", date_to="2023-02-01", question="Why?"
    )
    assert workspace.create_run(request) is report
    assert events == ["open", "close", "model", "open", "close"]
    assert "INSERT INTO investigations" in connection.execute.call_args.args[0]
    assert (
        json.loads(json.dumps(connection.execute.call_args.args[1][2].obj))["investigation_id"]
        == "test"
    )


def test_model_concurrency_limit_does_not_make_provider_call(monkeypatch):
    from reviewops import workspace

    @contextmanager
    def database():
        yield Mock()

    monkeypatch.setattr(workspace, "database", database)
    model = Mock()
    monkeypatch.setattr(workspace, "investigate", model)
    workspace.model_slots.acquire()
    workspace.model_slots.acquire()
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/runs",
                json={
                    "product_ids": ["B000000001"],
                    "date_from": "2023-01-01",
                    "date_to": "2023-02-01",
                    "question": "Why?",
                },
            )
            assert response.status_code == 429
            model.assert_not_called()
    finally:
        workspace.model_slots.release()
        workspace.model_slots.release()
