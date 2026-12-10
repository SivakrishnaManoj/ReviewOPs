# ReviewOPs

An evidence-first customer-feedback workspace. Import Amazon reviews, explore rating
trends, inspect complaints, and save AI investigations with citations and human decisions.

## Quick start

```sh
docker compose up --build
```

Open **http://localhost:8000**. Select **Explore demo** to try the full analyst workflow
with clearly labelled synthetic data. Demo reports use fixed templates, make no model
calls, and save demo labels/decisions only in your browser. They never enter PostgreSQL.

For real reviews, import a small Amazon Reviews 2023 JSONL file from **Data sources**
or use the streaming CLI below. Select a product and date range to see its metrics.
The selector starts with the 50 largest imported products; Data sources searches and
pages through the full catalogue. Dates are inclusive UTC dates, capped at 366 days.

To enable real investigations, copy `.env.example` to `.env` and set
`GEMINI_API_KEY` and a `GEMINI_MODEL` available to your project. Recreate the API
after configuration changes:

```sh
docker compose up -d --force-recreate api
```

Compose passes provider settings into the API. Quotas and model availability depend
on your account. Moonshot is an explicit alternative (`LLM_PROVIDER=moonshot`).
There is no automatic paid fallback. Preview evidence before spending a model call.

## Analyst workflow

1. **Data sources:** import up to 1,000 records / 1 MiB per browser upload. JSONL and
   JSON arrays use the publisher's original record fields. Invalid records and
   identity conflicts are reported. Repeat imports skip identical records.
2. **Overview:** inspect SQL counts, average ratings, negative rates, monthly trends,
   and comparisons with an earlier period. Negative means one or two stars.
3. **Review explorer:** search exact text or English full-text terms with stemming.
   Read the newest 20 matches and assign human complaint labels.
4. **Investigations:** ask a question, preview up to 20 recent negative text reviews,
   and run/save a report. One model call produces complaints, hypotheses, and actions.
   The server validates every review ID and verbatim quote.
5. **Saved reports:** reopen immutable snapshots, export JSON, and approve or reject
   recommendations with a reviewer name and note. Decisions are immutable.
   Approval records intent; it never executes an action or contacts another service.

Human theme percentages use **distinct labelled negative reviews** as the denominator.
Unlabelled reviews have unknown themes. Multiple themes can apply, so percentages can
total more than 100%. Selected model examples do not establish complaint prevalence.

## Larger datasets

```sh
uv run python -m scripts.amazon_ingest inspect --limit 200 --report data/processed/inspection.json
uv run python -m scripts.amazon_ingest --help
```

See [pipelines/README.md](pipelines/README.md) for profiling, product filtering,
streaming imports, rejection audit records, and coverage limitations. The Amazon 2023
normalizer rejects timestamps from October 2023 onward. Do not relabel recent data
as Amazon 2023 to bypass validation.

## Native development

Use Python 3.12, uv, and Docker Desktop for PostgreSQL:

```sh
uv sync --frozen
docker compose up -d db
```

Copy `.env.example` to `.env`, then:

```sh
uv run python -m scripts.migrate
uv run uvicorn reviewops.api:app --reload --port 8000
```

PowerShell: `Copy-Item .env.example .env`; macOS/Linux: `cp .env.example .env`.
If port 5432 is occupied, change the Compose host port and native `DATABASE_URL`
together. The internal container database URL still uses port 5432.

The frontend is plain ES modules and CSS in `src/reviewops/static`. It ships in the
Python package and Docker image. There is no frontend build step, CDN dependency,
or browser model key. `docker compose down` preserves database contents;
`docker compose down -v` deliberately deletes them.

## Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
node --test web/tests/*.test.mjs
node --check src/reviewops/static/app.js
```

Node 22+ is needed only for frontend checks. Python dependencies stay pinned in
`uv.lock`. Set `TEST_DATABASE_URL` only to a disposable database. CI supplies
PostgreSQL + pgvector and checks migrations, imports, retrieval, report persistence,
labels, approval conflicts, and containers. Model tests use a fake provider.

`/healthz` checks the process; `/readyz` checks database connectivity. Run migrations
before serving traffic. `/docs` provides HTTP contracts.
[docs/WORKSPACE.md](docs/WORKSPACE.md) documents persistence and operational boundaries.

## Hosting

The default is a local single-workspace application. For hosting, set
`APP_ENV=production`, configure a strong `DEMO_API_KEY`, and terminate HTTPS at a
reverse proxy. All `/api/` routes fail closed in hosted mode without a workspace key.
Enter that key in **Connection**; it stays in tab memory and clears on refresh.
Never enter provider keys in the browser.

This is shared workspace authentication, not user accounts or tenant isolation.
Reviewer names are self-reported, not verified identities. Use an identity-aware
proxy before organization-wide access. Saved model calls are capped at two in
flight per worker; apply per-user quotas at a gateway for public use.

Follow [docs/CLOUD_SETUP.md](docs/CLOUD_SETUP.md) for opt-in AWS delivery. Provision
database connectivity and secrets before deployment. Preparing this code does not
provision RDS, purchase services, or deploy infrastructure automatically.

## Interpretation

Counts describe imported reviews. A quote shows what a reviewer wrote, not proof of
a defect or cause. Reports separate complaints from hypotheses. Bounded excerpts
may omit context; selected examples cannot establish prevalence or theme changes.

Real-provider quality, latency, and quota behavior require evaluation with your
account and a labelled dataset. The synthetic demo is a workflow demonstration,
not a quality benchmark. Embedding similarity, multi-tenant identity, durable
background jobs, and external ticket execution are outside this release.
