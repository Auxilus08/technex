# Foundation Verification Report

Date: 2026-12-19  
Phase: 2.2  
Scope: reproducible foundation only; no optimization algorithms or synthetic operational metrics.

## Environment diagnosis

| Capability | Evidence | Status |
|---|---|---|
| Python | `Python 3.14.10` | PASS |
| Node.js/npm | `v24.22.0` / `11.19.1` | PASS |
| Docker Engine | `29.9.3` | PASS — client present |
| Docker Compose | Compose command absent | BLOCKED |
| PostgreSQL client | `psql 18.6` | PASS — client only |
| PostgreSQL service | `pg_isready: localhost:5432 - no response` | BLOCKED |
| npm registry | `EAI_AGAIN registry.npmjs.org` | BLOCKED |
| Localhost TCP access | sandbox returns `Operation not permitted` | BLOCKED |

## Backend/API

| Check | Status | Evidence |
|---|---|---|
| Route registration | PASS | `/api/v1/health`, GET, `HealthResponse` verified |
| In-process ASGI health | PASS | Direct ASGI harness and `httpx.ASGITransport` |
| CORS | PASS | Configured frontend origin returned |
| 404/error envelopes | PASS | Safe envelope and request IDs tested |
| Internal error redaction | PASS | Exception details not exposed |
| Live TCP HTTP | NOT RUN | Sandbox denies localhost socket access |
| Backend tests | PASS | `pytest -q`: 18 passed, 1 warning |
| Ruff/mypy/compile | PASS | All passed |

The previous ASGI timeout was reproduced for synchronous handlers using AnyIO thread offloading. Converting the health handler to `async def` made direct ASGI and `httpx.ASGITransport` checks complete. This identifies an environment/runtime interaction rather than a routing, CORS, database, or startup defect. Live Uvicorn TCP success remains unverified.

## Database/PostgreSQL/PostGIS

| Check | Status | Evidence |
|---|---|---|
| ORM/migration alignment | PASS | Seven master-data tables match |
| Offline PostgreSQL migration SQL | PASS | `alembic upgrade head --sql` |
| Model/constraint tests | PASS | Database suite: 7 passed, 1 warning |
| Deterministic seed logic | PASS | Isolated tests: 20 vehicles, 50 deliveries, 5 stations, 12 connectors |
| Seed idempotency logic | PASS | Second isolated seed returns zero inserts |
| Live PostgreSQL migration | BLOCKED | PostgreSQL unavailable; psycopg absent |
| Live PostgreSQL seed/count verification | BLOCKED | Same service limitation |
| PostGIS extension verification | BLOCKED | No live PostGIS service; schema currently uses numeric coordinates |

SQLite evidence is limited to isolated ORM/constraint behavior and is not PostgreSQL/PostGIS compatibility evidence.

## Frontend

| Check | Status | Evidence |
|---|---|---|
| Package JSON validity | PASS | `python -m json.tool frontend/package.json` |
| Dependency classification | PASS | Runtime/dev tooling separated |
| Version drift | PASS | `latest` replaced with bounded major ranges |
| Strict TypeScript configuration | PASS | `strict: true` enabled |
| Fabricated metrics/results scan | PASS | None found |
| Lockfile generation | BLOCKED | npm registry DNS failure; no manual lockfile |
| `npm ci` | NOT RUN | Requires lockfile |
| Production build/lint/typecheck | BLOCKED | Dependencies unavailable |

## Infrastructure and CI

| Check | Status | Evidence |
|---|---|---|
| Compose/CI YAML parse | PASS | Parsed successfully |
| PostGIS retained | PASS | `postgis/postgis:16-3.4` remains configured |
| Persistent DB volume | PASS | `evfleet_pgdata` configured |
| Health-gated dependencies | PASS | Backend waits for DB; frontend waits for backend |
| Service healthchecks | PASS | Backend and frontend healthchecks present |
| CI frontend stage | PASS | Lockfile generation, `npm ci`, lint, typecheck, build |
| CI PostGIS stage | PASS | Version, migration, double seed, counts, API/CORS smoke |
| Docker Compose execution | BLOCKED | Compose plugin absent; Docker daemon permission denied |

## CI status

CI is configured for network-enabled runners to execute backend quality checks, frontend installation/build, PostgreSQL/PostGIS migration and seed verification, and live API/CORS smoke tests. The hosted workflow itself has **NOT RUN** in this environment.

## Release blockers

Phase 2 remains incomplete until a suitable environment performs:

1. Frontend lockfile generation and commit.
2. `npm ci`, build, lint, and TypeScript checks.
3. Live PostgreSQL/PostGIS migration and seed verification.
4. Docker Compose startup, health, restart, and connectivity checks.
5. Live TCP FastAPI health and CORS checks.
6. Successful CI workflow execution.

No optimization implementation, fake metrics, or SQLite substitution for PostgreSQL verification was introduced.
