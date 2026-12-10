"""End-to-end HTTP workflows against a disposable PostgreSQL schema, with a fake model."""

import importlib
import os
import uuid
from contextlib import contextmanager

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from reviewops.ai.kimi import Completion
from reviewops.ai.models import Draft, ModelRun, ModelUsage
from reviewops.analytics import Analytics
from reviewops.api import app
from reviewops.config import get_settings
from scripts.migrate import migrate

SCOPE = {"product_ids": ["B000000001"], "date_from": "2023-01-01", "date_to": "2023-02-28"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("TEST_DATABASE_URL is not configured")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.delenv("DEMO_API_KEY", raising=False)
    get_settings.cache_clear()
    migrate(dsn)
    schema = "workspace_test_" + uuid.uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        for name in (
            "reviews",
            "ingestion_runs",
            "ingestion_rejections",
            "investigations",
            "action_decisions",
            "review_labels",
        ):
            admin.execute(
                sql.SQL("CREATE TABLE {}.{} (LIKE public.{} INCLUDING ALL)").format(
                    sql.Identifier(schema), sql.Identifier(name), sql.Identifier(name)
                )
            )

    @contextmanager
    def database():
        with psycopg.connect(dsn, options=f"-c search_path={schema},public") as connection:
            yield connection

    @contextmanager
    def analytics_session(_):
        with psycopg.connect(
            dsn, row_factory=dict_row, options=f"-c search_path={schema},public"
        ) as connection:
            yield Analytics(connection)

    monkeypatch.setattr("reviewops.workspace.database", database)
    monkeypatch.setattr("reviewops.analytics_routes.analytics_session", analytics_session)
    module = importlib.import_module("reviewops.ai.investigate")
    monkeypatch.setattr(module, "analytics_session", analytics_session)

    class Model:
        def analyse(self, evidence):
            review = evidence["evidence"][0]
            return Completion(
                Draft.model_validate(
                    {
                        "reported_complaints": [
                            {
                                "complaint_id": "c1",
                                "statement": "Reviewer reports a leak.",
                                "citations": [
                                    {"review_id": review["review_id"], "quote": "The bottle leaks"}
                                ],
                            }
                        ],
                        "suggested_explanations": [],
                        "recommended_actions": [
                            {
                                "statement": "Inspect the lid.",
                                "rationale": "Reproduce the report.",
                                "complaint_ids": ["c1"],
                            }
                        ],
                    }
                ),
                ModelRun(model="test", prompt_version="test", latency_ms=1, usage=ModelUsage()),
            )

    monkeypatch.setattr(module, "configured_model", lambda _: Model())
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        get_settings.cache_clear()


def records():
    return [
        {
            "parent_asin": "B000000001",
            "asin": "B000000001",
            "user_id": f"synthetic-{i}",
            "timestamp": 1673784000000 + i * 1000,
            "rating": rating,
            "title": "",
            "text": "The bottle leaks through its lid." if rating <= 2 else "Works well.",
        }
        for i, rating in enumerate([1, 2, 5, 4])
    ]


def ingest(client, rows=None):
    response = client.post(
        "/api/v1/imports",
        json={
            "category": "Test",
            "dataset_version": "test-v1",
            "records": records() if rows is None else rows,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.integration
def test_import_search_labels_and_exact_theme_denominators(client):
    assert ingest(client)["inserted"] == 4
    assert ingest(client)["already_present"] == 4
    assert len(client.get("/api/v1/imports").json()["imports"]) == 2
    products = client.get("/api/v1/products?query=B000000001").json()["products"]
    assert products[0]["total_reviews"] == 4
    summary = client.post("/api/v1/analytics/summary", json=SCOPE).json()
    assert summary["metrics"]["negative_rate_percent"] == 50
    response = client.post(
        "/api/v1/reviews/search", json={**SCOPE, "query": "leaking", "mode": "fulltext"}
    )
    assert response.status_code == 200, response.text
    matches = response.json()
    assert matches["matched_reviews"] == 2  # English stemming: leaking matches leaks.
    review_id = matches["reviews"][0]["review_id"]
    for theme in ("quality", "delivery", "quality"):
        assert (
            client.post(
                f"/api/v1/reviews/{review_id}/labels", json={"theme": theme, "reviewer": "Tester"}
            ).status_code
            == 201
        )
    themes = client.post("/api/v1/analytics/themes", json=SCOPE).json()
    assert themes["labelled_reviews"] == 1
    assert themes["negative_reviews"] == 2
    assert len(themes["themes"]) == 2
    assert all(row["percent_of_labelled"] == 100 for row in themes["themes"])


@pytest.mark.integration
def test_investigation_preview_save_read_approve_and_reject_duplicate(client):
    ingest(client)
    request = {**SCOPE, "question": "What problems are reported?"}
    preview = client.post("/api/v1/investigations/preview", json=request)
    assert preview.status_code == 200, preview.text
    assert preview.json()["coverage"]["selected_reviews"] == 2
    response = client.post("/api/v1/runs", json=request)
    assert response.status_code == 201, response.text
    report = response.json()
    assert report["status"] == "completed"
    run_id = report["investigation_id"]
    assert client.get("/api/v1/runs").json()["runs"][0]["investigation_id"] == run_id
    assert client.get(f"/api/v1/runs/{run_id}").json()["report"] == report
    decision = {"decision": "approved", "reviewer": "Tester", "note": "Reproduce first"}
    endpoint = f"/api/v1/runs/{run_id}/actions/0/decision"
    result = client.post(endpoint, json=decision)
    assert result.status_code == 201, result.text
    assert result.json()["executed"] is False
    assert client.post(endpoint, json=decision).status_code == 409
    assert (
        client.post(f"/api/v1/runs/{run_id}/actions/9/decision", json=decision).status_code == 404
    )
    assert client.get(f"/api/v1/runs/{run_id}").json()["decisions"][0]["reviewer"] == "Tester"


@pytest.mark.integration
def test_conflicting_import_does_not_overwrite_and_injection_is_data(client):
    ingest(client)
    changed = records()
    changed[0]["text"] = "Changed content"
    assert ingest(client, changed)["database_conflicts"] == 1
    assert (
        client.get("/api/v1/products", params={"query": "'; DROP TABLE reviews; --"}).json()[
            "products"
        ]
        == []
    )
    summary = client.post("/api/v1/analytics/summary", json=SCOPE).json()
    assert summary["metrics"]["total_reviews"] == 4
