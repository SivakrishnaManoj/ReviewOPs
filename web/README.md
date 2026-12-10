# Frontend

The shipped UI lives in `src/reviewops/static` and FastAPI serves it at /.
It uses browser-native ES modules and CSS, so the backend package and Docker image
include it without another build toolchain or CDN.

Run the API and open http://localhost:8000. Explore demo uses synthetic fixtures;
live mode uses relative /api/v1 routes. A failed live request never falls back to
demo output automatically.

Run `npm test` and `npm run check` here with Node 22+. No npm install is needed.
Tests cover metrics, date boundaries, citation provenance, report persistence,
immutable decisions, and theme denominators.

Dynamic text is escaped. Workspace keys stay in tab memory; provider credentials
never appear in browser configuration or local storage.
