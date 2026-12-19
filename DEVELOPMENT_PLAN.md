# Development Plan

## Phase 1 — Problem analysis

Obtain and analyze the EV fleet problem statement, users, constraints, integrations, and domain definitions. Output: updated requirements and traceability matrix.

## Phase 2 — Product specification

Approve one-depot/one-horizon MVP, synthetic-data scenario, decision-support workflow, formulas, hard/soft constraints, objectives, and demo narrative.

## Phase 3 — Architecture and technical design

Approve modular-monolith stack, canonical entities, migrations, API schemas, optimization interface, security posture, and fixture/provider strategy.

## Phase 4 — Parallel module development

Assign disjoint frontend, backend, database, AI, and test workspaces/file scopes. No agent changes shared contracts without lead review.

## Phase 5 — Integration

Validate contracts, migrations, environment configuration, and end-to-end flows. Resolve incompatibilities before feature expansion.

## Phase 6 — Testing and security

Run unit, integration, E2E, accessibility, abuse, and regression checks. Record failures honestly and fix release blockers.

## Phase 7 — Deployment and demo

Validate reproducible setup, seed/demo data, observability, fallback behavior, and a concise demonstration path.

## Phase 4 — Data and feasibility foundation

Implement only after approval: import/seed validation, units, route/energy estimator, deterministic feasibility checks, and baseline allocator.

Technical design gate: approve `OPTIMIZATION_MODEL.md`, `ENERGY_MODEL.md`, `METRICS_DEFINITIONS.md`, schema changes, and API run semantics before implementation.

## Phase 5 — Optimization and API

Implement staged assignment → routing → SOC simulation → charging → repair/scoring, persist snapshots/results, and expose run status/recommendations.

## Phase 6 — Dashboard and review

Build dashboard, planning workspace, assignment/route/charging views, review/publish boundary, and canonical metrics.

## Phase 7 — Integration and verification

Validate contracts, migrations, fallback providers, solver reproducibility, hard constraints, metric reconciliation, accessibility, and security.

Run deterministic optimization scenarios, invariant/property tests, baseline comparisons, job-abuse limits, and authorization tests.

## Phase 2 — Project foundation (current)

Implement only the runnable foundation: backend/frontend scaffolding, database models and migrations, deterministic seed data, environment configuration, Docker Compose, health checks, and engineering standards. Do not implement assignment, route optimization, SOC optimization, charging optimization, or dummy recommendation results.

Locked prototype configuration: one operating day, 20 vehicles, 50 deliveries, 5 stations, 15-minute slots, 20% configurable reserve, no delivery splitting, depot return required, connector-level capacity, deterministic fixtures, and roles `dispatcher`, `fleet_manager`, and `viewer`.

## Current gate

Phase 2 ends after real command verification of startup, database initialization, migrations, seed loading, health checks, backend tests, frontend build, type checks, and Docker Compose reproducibility. Optimization implementation remains the next phase and requires a separate review.

## Phase 2 verification status

Backend static checks, strict typing, direct health-contract tests, database model tests, and offline migration SQL generation passed. Live PostgreSQL execution, frontend dependency installation/build, HTTP socket probing, and Docker Compose execution remain unverified because this environment lacks PostgreSQL, npm registry access, localhost socket permission, and the Docker Compose plugin. Phase 2 is foundation-in-progress, not complete.
