# Persistent workspace

Migration `003_workspace.sql` appends report snapshots, immutable action decisions,
human labels, and an English full-text expression index. Existing migrations remain
unchanged. Migrate before starting the new API.

## API

| Method | Path below /api/v1 | Purpose |
| --- | --- | --- |
| GET | /configuration | Safe configuration flags; no secrets |
| GET | /products?query=&limit=50&offset=0 | Product catalogue and UTC coverage |
| POST | /analytics/summary, /analytics/monthly, /analytics/compare | Exact scoped SQL metrics |
| POST | /reviews/search | Literal or fulltext mode; at most 20 results |
| POST | /reviews/{id}/labels | Idempotent human complaint annotation |
| POST | /analytics/themes | Counts with labelled-review denominator |
| POST | /investigations/preview | Evidence preview without a provider call |
| POST | /runs | Generate, validate, persist; 201 after successful storage |
| GET | /runs?limit=30&offset=0 | Paginated history |
| GET | /runs/{id} | Request, report, timestamp, decisions |
| POST | /runs/{id}/actions/{index}/decision | Immutable approval/rejection; duplicates return 409 |
| POST | /imports | Bounded Amazon records and ingestion audit report |
| GET | /imports | Latest 30 ingestion runs |

The legacy POST /investigations remains compatible and returns an unsaved report.
The UI uses /runs. No raw SQL is accepted from the browser or model.

## Decisions and labels

Decision input: `{"decision":"approved","reviewer":"Analyst","note":"Reproduce first"}`.
Valid decisions are approved and rejected. Unknown reports/actions return 404.
A unique constraint makes the first concurrent decision win; later requests return
409. No external action executor is present.

Label input: `{"theme":"quality","reviewer":"Analyst"}`. Themes are quality, delivery,
value, usability, support, and other. Duplicate review/theme pairs are idempotent.
Labels apply only to imported Amazon negative reviews. Coverage counts every scoped
negative review; percentages use distinct labelled reviews. Unlabelled reviews
remain unknown. Reviewer fields are self-reported, not authenticated identities.

## Import contract

```json
{
  "category": "Electronics",
  "dataset_version": "amazon-2023-local-v1",
  "records": [{
    "parent_asin": "B000000001",
    "asin": "B000000001",
    "user_id": "synthetic-person",
    "timestamp": 1673784000000,
    "rating": 2,
    "title": "Synthetic example",
    "text": "The bottle leaks through its lid."
  }]
}
```

This example is synthetic; do not mix it into real analysis. Reviewer IDs contribute
to a stable hash and are not stored as separate fields. The browser caps files at
1 MiB / 1,000 records. The HTTP boundary caps request bodies at 2 MiB, including
chunked bodies, before JSON parsing. Larger imports use the streaming CLI.

Imports commit in batches and report rejections/conflicts; they are not an
all-or-nothing replacement of the dataset.

## Reliability boundaries

- Model calls happen after SQL snapshot connections close. Saved report calls have
  a two-call concurrency limit per worker. Each provider call is bounded, without
  automatic retry or fallback. Invalid citations are never persisted.
- Reports persist after validation. A process failure after a model call but before
  commit can lose the result; retry may incur another call. This release does not
  claim durable jobs or exactly-once provider invocation. Check history after an
  ambiguous timeout.
- A shared key protects all hosted API routes. Static assets and health checks stay
  public. HTTPS, quotas, backups, retention, and access management are deployment
  responsibilities.
- English stemming and web-search syntax are lexical retrieval, not multilingual
  semantic search. SQL totals remain independent of the retrieval result cap.
- Demo reviews, labels, and decisions stay separate from live PostgreSQL data.
  Fixed-template demo output is visibly labelled; it is never presented as real AI.
