# Retrieval

Analytics.search in reviewops/analytics.py implements bounded, parameterized
retrieval over product/date scope. Literal mode preserves exact-text behavior.
Full-text mode uses PostgreSQL English websearch_to_tsquery with the matching GIN
expression index from migration 003.

Both return newest matches, stable IDs, and excerpt truncation metadata.
Results are supporting examples, never prevalence denominators.

Investigations select recent negative text reviews independently of question
wording. SQL metrics cover the full declared scope. Semantic embedding retrieval
is not part of this release.
