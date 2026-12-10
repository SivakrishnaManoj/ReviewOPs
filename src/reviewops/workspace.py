"""Persistent analyst workspace. All SQL parameters are data, never generated SQL."""

import io
import json
from contextlib import contextmanager
from threading import BoundedSemaphore
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from reviewops.ai.investigate import investigate, prepare
from reviewops.analytics import WHERE_SCOPE
from reviewops.analytics_contracts import SOURCE, Scope
from reviewops.config import get_settings
from reviewops.contracts import InvestigationPreview, InvestigationRequest, InvestigationResponse
from reviewops.ingestion.pipeline import PostgresSink, process

router = APIRouter(prefix="/api/v1", tags=["workspace"])
model_slots = BoundedSemaphore(2)


@contextmanager
def database():
    configured = get_settings().database_url
    if not configured or not configured.get_secret_value():
        raise HTTPException(503, "Review database is not configured")
    try:
        with psycopg.connect(
            configured.get_secret_value(),
            connect_timeout=5,
            options="-c statement_timeout=15000 -c lock_timeout=2000",
        ) as connection:
            yield connection
    except psycopg.Error:
        raise HTTPException(
            503, "Review database is unavailable; check readiness and migrations"
        ) from None


def get_connection():
    with database() as connection:
        yield connection


Connection = Annotated[psycopg.Connection, Depends(get_connection)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Decision(Input):
    decision: Literal["approved", "rejected"]
    reviewer: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=2000)


class Label(Input):
    theme: Literal["quality", "delivery", "value", "usability", "support", "other"]
    reviewer: str = Field(min_length=1, max_length=100)


class ImportRequest(Input):
    category: str = Field(pattern=r"^[A-Za-z][A-Za-z_]{0,79}$")
    dataset_version: str = Field(min_length=1, max_length=100)
    records: list[dict] = Field(min_length=1, max_length=1000)


@router.get("/configuration")
def configuration():
    settings = get_settings()
    key = (
        settings.gemini_api_key if settings.llm_provider == "gemini" else settings.moonshot_api_key
    )
    return {
        "database_configured": bool(settings.database_url),
        "model_configured": bool(key and key.get_secret_value().strip()),
        "provider": settings.llm_provider,
        "model": settings.gemini_model
        if settings.llm_provider == "gemini"
        else settings.kimi_model,
    }


@router.get("/products")
def products(
    connection: Connection,
    query: str = Query(default="", max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT product_id, COUNT(*) AS total_reviews,
               MIN(reviewed_at AT TIME ZONE 'UTC')::date AS date_from,
               MAX(reviewed_at AT TIME ZONE 'UTC')::date AS date_to
               FROM reviews WHERE source = %s AND strpos(product_id, upper(%s)) > 0
               GROUP BY product_id ORDER BY total_reviews DESC, product_id LIMIT %s OFFSET %s""",
            (SOURCE, query, limit + 1, offset),
        )
        rows = cursor.fetchall()
    return {"products": rows[:limit], "has_more": len(rows) > limit, "offset": offset}


@router.post("/investigations/preview", response_model=InvestigationPreview)
def preview(request: InvestigationRequest):
    return prepare(request, get_settings())


@router.post("/runs", response_model=InvestigationResponse, status_code=201)
def create_run(request: InvestigationRequest):
    # Verify the persistence schema before spending a model call. Close before model latency.
    with database() as connection:
        connection.execute("SELECT investigation_id FROM investigations LIMIT 0")
    if not model_slots.acquire(blocking=False):
        raise HTTPException(429, "Two investigations are already running; try again shortly")
    try:
        report = investigate(request, get_settings())
        with database() as connection:
            connection.execute(
                "INSERT INTO investigations (investigation_id, request, report) "
                "VALUES (%s, %s, %s)",
                (
                    report.investigation_id,
                    Jsonb(request.model_dump(mode="json")),
                    Jsonb(report.model_dump(mode="json")),
                ),
            )
        return report
    finally:
        model_slots.release()


@router.get("/runs")
def runs(
    connection: Connection,
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            """SELECT investigation_id, request, created_at, report->>'status' AS status
               FROM investigations ORDER BY created_at DESC, investigation_id LIMIT %s OFFSET %s""",
            (limit + 1, offset),
        )
        rows = cursor.fetchall()
    return {"runs": rows[:limit], "has_more": len(rows) > limit}


def stored_run(connection, investigation_id):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT * FROM investigations WHERE investigation_id = %s", (investigation_id,)
        )
        result = cursor.fetchone()
        if result is None:
            raise HTTPException(404, "Investigation not found")
        cursor.execute(
            "SELECT * FROM action_decisions WHERE investigation_id = %s ORDER BY action_index",
            (investigation_id,),
        )
        result["decisions"] = cursor.fetchall()
    return result


@router.get("/runs/{investigation_id}")
def run(investigation_id: str, connection: Connection):
    return stored_run(connection, investigation_id)


@router.post("/runs/{investigation_id}/actions/{action_index}/decision", status_code=201)
def decide(investigation_id: str, action_index: int, request: Decision, connection: Connection):
    saved = stored_run(connection, investigation_id)
    if not 0 <= action_index < len(saved["report"]["recommended_actions"]):
        raise HTTPException(404, "Action not found")
    row = connection.execute(
        """INSERT INTO action_decisions
           (investigation_id, action_index, decision, reviewer, note) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT DO NOTHING RETURNING decision""",
        (investigation_id, action_index, request.decision, request.reviewer, request.note),
    ).fetchone()
    if row is None:
        raise HTTPException(409, "Action already has an immutable decision")
    return {"decision": request.decision, "executed": False}


@router.post("/reviews/{review_id}/labels", status_code=201)
def label(review_id: str, request: Label, connection: Connection):
    row = connection.execute(
        "SELECT rating FROM reviews WHERE review_id = %s AND source = %s", (review_id, SOURCE)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Review not found")
    if row[0] > 2:
        raise HTTPException(422, "Complaint labels apply only to negative reviews")
    connection.execute(
        """INSERT INTO review_labels (review_id, theme, reviewer) VALUES (%s, %s, %s)
           ON CONFLICT DO NOTHING""",
        (review_id, request.theme, request.reviewer),
    )
    return {"review_id": review_id, "theme": request.theme}


@router.post("/analytics/themes")
def themes(scope: Scope, connection: Connection):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"""WITH scoped AS (SELECT review_id FROM reviews WHERE {WHERE_SCOPE} AND rating <= 2),
            labelled AS (SELECT DISTINCT l.review_id FROM review_labels l
                         JOIN scoped USING(review_id))
            SELECT (SELECT COUNT(*) FROM scoped) AS negative_reviews,
                   (SELECT COUNT(*) FROM labelled) AS labelled_reviews""",
            scope.sql_parameters(),
        )
        coverage = cursor.fetchone()
        cursor.execute(
            f"""SELECT theme, COUNT(*) AS reviews FROM review_labels JOIN reviews USING(review_id)
                WHERE {WHERE_SCOPE} AND rating <= 2 GROUP BY theme ORDER BY reviews DESC, theme""",
            scope.sql_parameters(),
        )
        rows = cursor.fetchall()
    denominator = coverage["labelled_reviews"]
    return {
        **coverage,
        "themes": [
            {
                **row,
                "percent_of_labelled": round(100 * row["reviews"] / denominator, 2)
                if denominator
                else None,
            }
            for row in rows
        ],
        "limitations": [
            "Human labels only; unlabelled reviews have unknown themes.",
            "Multiple labels per review are allowed; percentages can exceed 100%.",
        ],
    }


@router.post("/imports", status_code=201)
def import_reviews(request: ImportRequest, connection: Connection):
    stream = io.BytesIO("\n".join(json.dumps(row) for row in request.records).encode())
    sink = PostgresSink(
        connection,
        request.category,
        request.dataset_version,
        {"method": "browser", "rows": len(request.records)},
    )
    try:
        summary = process(stream, limit=0, sink=sink)
        sink.finish(summary)
    except Exception:
        sink.finish()
        raise
    return {"run_id": str(sink.run_id), **summary}


@router.get("/imports")
def imports(connection: Connection):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""SELECT run_id, category, dataset_version, status, summary, started_at,
            finished_at FROM ingestion_runs ORDER BY started_at DESC LIMIT 30""")
        return {"imports": cursor.fetchall()}
