# Task Register

## Phase 1.5 complete

- [x] Analyze the EV fleet scheduling problem statement.
- [x] Separate explicit, inferred, and optional requirements.
- [x] Define users, journeys, MVP, optimization method, and acceptance criteria.
- [x] Update planning documents and traceability matrix.

## Phase 2 — Foundation in progress

- [x] Approve product requirements and MVP in principle.
- [x] Approve optimization methodology, constraints, objective priorities, and metrics in principle.
- [x] Approve architecture and technology stack in principle.
- [x] Complete dedicated Database, Optimization, and Security specialist reviews.

## Phase 1.6 technical design complete

- [x] Define optimization stages, variables, constraints, complexity, failure conditions, and explanations.
- [x] Define energy/SOC/charging equations and numerical example.
- [x] Validate schema with snapshots, plans, route legs, availability, and typed metrics.
- [x] Define metric formulas and source data.
- [x] Define deterministic baseline and optimization test strategy.
- [x] Review security, API state semantics, provider adapters, and worker necessity.
- [x] Create `OPTIMIZATION_MODEL.md`, `ENERGY_MODEL.md`, `METRICS_DEFINITIONS.md`, and `TEST_STRATEGY.md`.

## Phase 2 ownership matrix

| Workstream | Owner | Write scope | Dependencies |
|---|---|---|---|
| Backend foundation | Agent A | `backend/app/api`, `backend/app/core`, `backend/app/main.py`, backend API tests | Database models/contracts |
| Database foundation | Agent B | `backend/app/db`, `backend/app/models`, `backend/alembic`, seed module/tests | Locked schema |
| Frontend foundation | Agent C | `frontend/**` | API shape only; no backend edits |
| QA/engineering standards | Agent D | `tests/**`, `pyproject.toml`, `.github/**` | Backend importability; no feature logic |
| Orchestrator/integration | Lead | `docker-compose.yml`, `.env.example`, `README.md`, shared docs, integration fixes | All agent reports |

Agents must not modify another workstream's files or shared contracts without lead review. Optimization logic is explicitly out of scope for Phase 2.

## Phase 2 foundation tasks

- [ ] Backend starts with FastAPI, Pydantic, versioned health endpoint, and safe error handling.
- [ ] Database models, migrations, constraints, and deterministic seed data load.
- [ ] Frontend starts with Vite/React/TypeScript responsive shell.
- [ ] QA tooling, type checking, formatting, linting, and initial CI are configured.
- [ ] Docker Compose starts the foundation services reproducibly.
- [ ] Run all quality gates and record actual outputs.

## Phase 2 verification results

- [x] `pytest -q` — 16 passed, 1 warning.
- [x] `ruff format --check .` — passed.
- [x] `ruff check .` — passed.
- [x] `mypy backend` — passed.
- [x] Backend compile/import verification — passed.
- [x] `alembic upgrade head --sql` — PostgreSQL migration SQL generated successfully.
- [x] `uvicorn app.main:app` — process started and application startup completed.
- [ ] Live HTTP health probe — blocked by sandbox socket policy (`Operation not permitted`).
- [ ] Live PostgreSQL migration/seed — PostgreSQL unavailable; psycopg installation was blocked by unavailable package-index network.
- [ ] Frontend build/typecheck/lint — npm dependencies could not be installed; no `node_modules` or lockfile exists.
- [ ] Docker Compose — Docker is installed, but the Compose plugin is unavailable and `docker-compose` is absent.

## Phase 2.1 stabilization findings

- [x] Backend route and error-contract tests added; no backend source changes were required.
- [x] Database coordinate and hard/soft deadline constraints strengthened; database suite now has 7 passing tests.
- [x] Frontend tooling dependencies moved to `devDependencies`; missing React/Node type packages declared.
- [x] Docker health checks, health-gated service dependencies, persistent PostGIS volume, and explicit package discovery added.
- [ ] Generate `frontend/package-lock.json` when registry/cache access is available.
- [ ] Execute live PostgreSQL/PostGIS migration and deterministic seed verification.
- [ ] Execute Docker Compose startup and health checks in a Docker-capable environment.

## Phase 2.2 foundation verification

- [x] Diagnose the local Python, Node/npm, Docker, PostgreSQL, registry, and localhost capabilities.
- [x] Run the executable backend tests, lint, formatting, type, compile, migration-SQL, and ASGI contract checks.
- [x] Identify and document the synchronous ASGI dispatch timeout; make the health handler asynchronous and add regression coverage.
- [x] Configure CI for frontend installation/build, PostgreSQL/PostGIS migration and seed verification, and live API smoke tests.
- [x] Create [FOUNDATION_VERIFICATION.md](FOUNDATION_VERIFICATION.md) with PASS, FAIL, BLOCKED, and NOT RUN classifications.
- [ ] Generate and commit `frontend/package-lock.json` in a network-enabled npm environment.
- [ ] Run `npm ci`, frontend lint, TypeScript checks, and production build.
- [ ] Run live PostgreSQL/PostGIS migration, seed idempotency, counts, and constraint checks.
- [ ] Run Docker Compose startup, health, restart, and connectivity checks.
- [ ] Run live TCP API/CORS checks and hosted CI workflow.

## Later phases

## Phase 3 energy engine

- [x] Define and implement isolated deterministic longitudinal energy simulation.
- [x] Implement immutable typed inputs, outputs, provenance, and model versioning.
- [x] Implement rolling, aerodynamic, grade, acceleration, auxiliary, drivetrain, and bounded regeneration terms.
- [x] Implement SOC reserve feasibility, first violation reporting, and energy-deficit reporting.
- [x] Add deterministic physics invariants and regression tests.
- [x] Create `MODEL_VALIDATION.md` and `PHASE_3_PLAN.md`.
- [x] Add explicit motor propulsion and battery discharge power limits.
- [x] Make positive energy deficits infeasible independently of reserve policy.
- [x] Add typed route inputs, validation policy, provenance and quality classes.
- [x] Add deterministic bounded scenarios and one-factor sensitivity analysis.
- [x] Add route-quality, uncertainty and depletion regression tests.
- [x] Remediate provenance completeness, grade contradictions and distance preservation.
- [x] Add explicit requested/actual/unserved battery-energy accounting.
- [x] Validate scenario bounds, nominal values and sensitivity auditability.
- [x] Complete Phase 3.4 energy-engine acceptance with caveats.
- [x] Verify stable public integration contracts for future charging and fleet optimization.
- [ ] Validate against FASTSim and measured telemetry where available.
- [ ] Persist energy results or expose them through an API.
- [ ] Begin routing, assignment, or dashboard work only after review approval.

## Phase 4 — charging simulation and scheduling

- [x] Complete Phase 4.1 charging domain and scheduling design contracts.
- [x] Define AC/DC charging boundaries, losses, curves and effective-power limits.
- [x] Define deterministic charging simulation versus future CP-SAT responsibilities.
- [x] Define charging validation invariants, edge cases and test traceability.
- [x] Implement the isolated deterministic charging session simulator.
- [x] Add charging-session accounting, curve and typed-status tests.
- [x] Implement deterministic connector availability and shared station-capacity validation.
- [x] Add connector overlap, availability-block and variable-power capacity tests.
- [x] Validate connector rated power/basis, duplicate vehicle IDs, incompatibility status, and capacity-validator version.
- [x] Complete Phase 4.4.1 charging scheduling mathematical formulation.
- [x] Independently review and accept the Phase 4.4.1 formulation with documented caveats.
- [x] Implement Phase 4.4.2.1 candidate pattern contracts and deterministic simulator-backed generation.
- [x] Implement Phase 4.4.2.2 CP-SAT pattern selection and hard constraints.
- [x] Implement Phase 4.4.2.2-C peak envelopes, hard coverage, fixed snapshot checks, safe scaling, stable identity and required solver installation.
- [x] Phase 4.4.2.3.1 mathematical objective hierarchy, four independent reviews and [decision record](CHARGING_OBJECTIVE_REVIEW.md).
- [x] Phase 4.4.2.3.2 implementation readiness and contract verification, four independent specialist reviews, and [readiness report](CHARGING_IMPLEMENTATION_READINESS.md).
- [x] Phase 4.4.2.3.3 versioned optimization request/result/proof contracts and evidence policy, with independent specialist reviews in five areas; see [contract design](CHARGING_OPTIMIZATION_CONTRACT.md).
- [x] Phase 4.4.2.3.4 audit MVP G/W/N evidence flow and canonical identity; see [objective evidence audit](CHARGING_MVP_EVIDENCE_AUDIT.md).
- [x] Phase 4.4.2.3.5 define grid-energy boundary/conversion evidence contract and backward-compatibility policy; see [grid energy evidence contract](CHARGING_GRID_ENERGY_EVIDENCE.md).
- [x] Phase 4.4.2.3.6 audit evidence origin/fingerprint coverage and complete four independent read-only reviews; see [evidence origin audit](CHARGING_EVIDENCE_ORIGIN_AUDIT.md).
- [x] Phase 4.4.2.3.7 define authority, approval, lifecycle, candidate evidence identity migration and G eligibility governance; see [energy evidence governance](CHARGING_ENERGY_EVIDENCE_GOVERNANCE.md).
- [x] Phase 4.4.2.3.8 implement isolated evidence registry contracts, verified registry/approval preflight, conversion approval records, candidate-bound v1 fingerprints and fail-closed G evidence assessment; see [evidence implementation report](CHARGING_EVIDENCE_IMPLEMENTATION.md). No G coefficient reconstruction or optimizer integration.
- [ ] Name and authorize evidence-governance roles; approve the modeled boundary/source registry and any conversion evidence standard; separately implement and validate evidence capture; approve opening-relative delay operationally.
- [ ] Provide a trusted registry/signature and current-revision service with durable lifecycle audit/revocation; validate planning-scope/library completeness; perform exact G reconstruction and solver-bound checks; bind preflight's library fingerprint to the optimizer's exact inputs.
- [ ] Implement and verify sequential optimization, bounded arithmetic, stopping semantics and canonical tie resolution.
- [ ] Enable optional scoring only with complete checkpoint evidence. Keep unsupported stages disabled.
- [ ] Later schedule extraction, exact Phase 4.2 re-simulation, Phase 4.3 capacity and Phase 3 route validation before publication.
- [ ] Add charging persistence/API adapters after domain acceptance.

- [ ] Implement disjoint frontend/backend/database/AI modules.
- [ ] Integrate and validate contracts.
- [ ] Execute QA and security gates.
- [ ] Prepare deployment and demonstration.

## Assignment status

Phase 1.6 review agents returned actual reports from Optimization Engineer, Database Engineer, Security Engineer, Backend Engineer, and QA Engineer. Phase 2 agents returned actual foundation work from Backend, Database, Frontend, and QA/Standards agents. The lead integrated root infrastructure and performed the available verification; blocked gates remain explicitly open.
