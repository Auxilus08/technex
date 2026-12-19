# Sustainable EV Fleet Foundation

The backend includes the Phase 3 energy engine, charging simulation, capacity validation,
simulator-backed charging candidates, CP-SAT selection, and a persisted one-day planning API.
The local demo provides both a baseline assignment and a separate charging-required scenario.

## Stack

- Backend: Python, FastAPI, Pydantic Settings, SQLAlchemy, Alembic
- Database: PostgreSQL/PostGIS
- Frontend: React, TypeScript, Vite
- Infrastructure: Docker Compose

## Prototype defaults

One operating day, 20 vehicles, 50 deliveries, 6 unevenly distributed charging stations, 15 connectors, 15-minute slots, configurable 20% reserve, no delivery splitting, required depot return, connector-level charging, deterministic fixtures, and dispatcher/fleet-manager/viewer roles.

## Backend installation

Use CPython 3.12–3.14. Production installation with `python -m pip install .`
includes OR-Tools 9.15.6755, pinned in `pyproject.toml` for solver reproducibility.
Docker uses this same manifest on Python 3.12 slim. Use a platform with a
compatible [OR-Tools wheel](https://pypi.org/project/ortools/9.15.6755/#files).
There is no separate optimization extra or Python lockfile. Other dependencies
use version ranges, so installations can differ.

## Local backend setup

```bash
python -m pip install -e '.[dev]'
python -c "from ortools.sat.python import cp_model; cp_model.CpSolver()"
DATABASE_URL=sqlite:////tmp/evolve-mvp.db alembic -c backend/alembic.ini upgrade head
DATABASE_URL=sqlite:////tmp/evolve-mvp.db PYTHONPATH=backend python -m app.seed
DATABASE_URL=sqlite:////tmp/evolve-mvp.db PYTHONPATH=backend uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Health endpoint: `http://localhost:8000/api/v1/health`.

## Frontend setup

```bash
cd frontend
npm install
npm run dev
```

The frontend loads the operational fixture, submits either planning scenario, and renders the returned
assignments, SOC traces, charging sessions, capacity validation, objective stages, and diagnostics. Its
interactive map loads visible OpenStreetMap tiles on demand and overlays selected fixture routes and station
locations; the tile basemap requires internet access and route lines are not road-matched.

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

## Phase 4.5 planning and charging behavior

`DEMO_OPERATIONAL` is an explicitly sequential, two-stage profile, not a joint
assignment-and-charging optimization. The assignment CP-SAT model enforces
delivery coverage, individual delivery payload, service windows, battery reserve,
and depot-return travel time between delivery sorties. It minimizes integer-Wh
physics-simulated synthetic depot-round-trip energy proxies for each
vehicle/delivery candidate at 100% starting SOC, then a bounded stable
vehicle-rank term. This objective is a candidate proxy; it does not optimize
the final chained route energy. An ordered-route stage enumerates the at-most
four assigned deliveries per vehicle, schedules feasible depot → delivery →
depot sorties, and replays every leg through the energy simulator. The fixture
routing provider uses a deterministic geodesic distance multiplier, not live
road geometry or traffic data.

When a charging obligation is present, the charging candidate generator
simulates bounded session alternatives. A separate CP-SAT selector minimizes
positive-duration sessions and applies connector, availability, mandatory
obligation, and station-power constraints. The selected pre-shift session is
replayed in the charging simulator, independently checked by the station-capacity
validator, and represented as a charging stop at the depot before route
departures. Route legs are then re-simulated from post-charge SOC, and a separate
validation pass checks stop ordering, time windows, delivery coverage, payload,
session linkage, leg energy, and reserve. The two solver stages do not optimize
a global route-energy/charging-count trade-off.

The `BASELINE` scenario remains a zero-session regression. The
`CHARGING_REQUIRED` fixture sets EV-001 to 21% SOC, requires two named
deliveries on it, and charges it to 40% at the synthetic Depot Fast Hub before
service. Its CCS compatibility, DC curve, 0.94 charging efficiency, and 160 kW
station limit are fixture assumptions. Efficiency is used only by the charging
simulator; it is not approved G evidence. G (comparable grid energy) and W
(charging-start delay) remain disabled. Route battery energy is not used as a
substitute for grid energy. Route sorties return to the depot after each
delivery, so the MVP does not model multi-delivery onboard payload accumulation
or off-depot charging detours. Plans remain proposals and have no approval
workflow.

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
