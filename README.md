# Sustainable EV Fleet Foundation

Phase 2 establishes the runnable project foundation only. Vehicle assignment, route optimization, SOC optimization, charging optimization, and generated metrics are intentionally not implemented yet.

## Stack

- Backend: Python, FastAPI, Pydantic Settings, SQLAlchemy, Alembic
- Database: PostgreSQL/PostGIS
- Frontend: React, TypeScript, Vite
- Infrastructure: Docker Compose

## Prototype defaults

One operating day, 20 vehicles, 50 deliveries, 5 charging stations, 15-minute slots, configurable 20% reserve, no delivery splitting, required depot return, connector-level charging, deterministic fixtures, and dispatcher/fleet-manager/viewer roles.

## Local backend setup

```bash
python -m pip install -e '.[dev]'
cp .env.example .env
PYTHONPATH=backend alembic -c backend/alembic.ini upgrade head
PYTHONPATH=backend python -m app.seed
PYTHONPATH=backend uvicorn app.main:app --reload --port 8000
```

Health endpoint: `http://localhost:8000/api/v1/health`.

## Frontend setup

```bash
cd frontend
npm install
npm run dev
```

The frontend intentionally shows foundation states and does not display fabricated optimization results.

## Docker Compose

```bash
docker compose up --build
```

The database is available on port 5432, backend on 8000, and frontend on 5173. Docker execution must be verified in the target environment; no success is implied by this document.

## Quality checks

```bash
ruff format --check .
ruff check .
mypy backend
pytest -q
cd frontend && npm run lint && npm run build
```

Record failures rather than treating unavailable local tools or services as passing checks.

## Phase 2.1 verification record

Verified in the current environment:

- `pytest -q` — 18 passed, 1 warning.
- `ruff format --check .` — passed.
- `ruff check .` — passed.
- `mypy backend` — passed for 20 backend source files.
- `python -m compileall -q backend` — passed.
- `alembic upgrade head --sql` — PostgreSQL migration SQL generated successfully.
- FastAPI process startup — passed; application startup completed.
- YAML parsing for Compose and CI files — passed.
- Python wheel build with `--no-deps --no-build-isolation` — passed.

Not verified because of environment limitations:

- Live HTTP request: localhost socket access is denied by the sandbox; route and response contracts are tested in-process.
- Live PostgreSQL/PostGIS migration and seed: no PostgreSQL service is running and `psycopg` is unavailable locally.
- Frontend install/build/lint/typecheck: npm registry access returns `EAI_AGAIN`; no local npm cache or lockfile is available.
- Docker Compose: Docker is installed, but the Compose plugin and `docker-compose` binary are unavailable; Docker API access is also denied.

Required environment for full verification:

- Python 3.12–3.14 with project dependencies installed
- Node.js 22 and npm registry access, or a supplied `frontend/package-lock.json` and cached packages
- PostgreSQL 16 with PostGIS 3.4, reachable at the configured `DATABASE_URL`
- Docker Engine with the Compose v2 plugin

Phase 2.1 is not marked fully verified until the blocked checks run successfully in a suitable environment.

## Phase 2.2 foundation verification

The current verification evidence, exact command results, and release blockers are recorded in [FOUNDATION_VERIFICATION.md](FOUNDATION_VERIFICATION.md). The repository is not marked fully verified: npm registry access, PostgreSQL/PostGIS, Docker Compose, localhost TCP, and hosted CI execution remain environment-blocked.
