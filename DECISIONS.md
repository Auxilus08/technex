# Architecture Decisions

## D-001 — Planning before implementation

Status: accepted. The current turn creates documentation only and does not implement application code.

## D-002 — EV fleet scheduling is the product domain

Status: accepted in Phase 1.5. The platform optimizes EV delivery assignments, routes, charging schedules, and fleet analytics from the five data categories in the challenge.

## D-003 — Subagent execution status

Status: recorded. The multi-agent tools are installed and expose spawn, parallel orchestration, wait, send, resume, and close operations. Spawn attempts were rejected by the runtime with `agent thread limit reached`; therefore zero independent agents were actually created in this run.

## D-004 — Default architecture shape

Status: provisional. Use a React dashboard, FastAPI modular monolith, PostgreSQL/PostGIS, optimization worker/solver, and isolated routing/charging adapters.

## D-005 — MVP focus

Status: provisional. Prioritize one demonstrable end-to-end user journey, with validation, clear success/failure states, contract tests, and reproducible setup. Defer broad personas, complex permissions, advanced analytics, and production-scale infrastructure until required by the problem.

## D-006 — Specialist review wave

Status: complete for Phase 1.6. Optimization, Database, Security, Backend, and QA agents returned technical reviews. No implementation or tests were performed.

## D-007 — Conventional optimization over AI/ML

Status: proposed. The problem is constrained assignment/routing/scheduling. Use deterministic feasibility checks and conventional mathematical/heuristic optimization for the MVP. AI/ML is not required by the statement and must not override solver feasibility.

## D-008 — Staged optimizer with feedback

Status: proposed. Use assignment, route generation, energy simulation, charging schedule, repair, and scoring as staged components. Defer a fully joint solver due to implementation, data, runtime, and explainability risk.

## D-009 — Fixture fallback for integrations

Status: proposed. Routing and station providers are not mandated. Normalize live providers behind adapters, but guarantee deterministic fixture fallback and label source/freshness.

## D-010 — Security baseline

Status: proposed after Security Engineer review. Validate all operational inputs server-side; keep credentials server-side; authorize fleet/scenario access; protect against duplicate submissions; redact logs; preserve audit/review history; and fail closed when provider or solver errors make feasibility unknown. Payments, charger control, and personal driver data are out of MVP scope.

## D-011 — Coupled CP-SAT feasibility core

Status: proposed after Optimization Engineer review. Use candidate pruning plus CP-SAT assignment/time/energy/charger constraints. A staged pipeline is acceptable only when candidates carry charging feasibility or are re-solved after schedule failure. Greedy is baseline/repair only.

## D-012 — Immutable scenarios and versioned plans

Status: proposed after Database and Backend reviews. Runs bind to immutable scenario snapshots; plans are separate reviewed/published artifacts; completed runs and published plans are immutable.

## D-013 — Event-derived metrics

Status: proposed. Compute dashboard metrics from persisted route legs, SOC, availability, and charging-session records using explicit units and planned/estimated/actual labels.

## D-014 — In-process executor for MVP

Status: proposed after Backend review. Preserve asynchronous API states but use a bounded in-process executor initially. Add a separate worker only when measured workload or durability/concurrency needs justify it.

## D-015 — Phase 2 foundation scope

Status: accepted. Phase 2 creates only runnable scaffolding, master-data persistence, migrations, deterministic seed data, health checks, frontend shell, and engineering standards. Assignment, routing, energy, charging optimization, and fabricated dashboard results are excluded.

## D-016 — Prototype operational defaults

Status: accepted as configurable defaults. One day, 20 vehicles, 50 deliveries, 5 stations, 15-minute slots, 20% reserve, no splitting, required depot return, connector-level charging, deterministic fixtures, and dispatcher/fleet-manager/viewer roles.

## D-017 — Phase 2 verification is incomplete

Status: recorded. Backend tests/static checks and offline migration generation pass. Live PostgreSQL, frontend build, HTTP socket probe, and Docker Compose execution are blocked by the current environment; no successful results are claimed for them.
