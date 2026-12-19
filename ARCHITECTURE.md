# Provisional Architecture

## Status

Draft only; ready for human approval before implementation.

## Proposed default shape

For a typical hackathon web product, use a small responsive frontend, a single backend API, a relational database, and narrowly scoped external/AI adapters. Keep domain logic in the backend and isolate vendor-specific integrations behind interfaces.

```text
Browser UI -> HTTP API -> Domain services -> PostgreSQL
                         |-> Integration adapters
                         |-> AI/ML adapter (only if justified)
```

## Boundaries

- Frontend: presentation, client state, form interaction, accessibility.
- API: authentication boundary, validation, serialization, rate limits, error shape.
- Domain services: business rules and orchestration; no UI or vendor coupling.
- Persistence: repositories, migrations, constraints, transactions.
- Adapters: external APIs, model providers, notifications, file/object storage.

## Provisional technology selection

Choose technologies already supported by the workspace/team and optimize for delivery speed, testability, and deployability. A conventional TypeScript or Python API plus PostgreSQL and a modern browser frontend is a reasonable default, but no stack is approved yet. The architecture review recommends a modular monolith rather than microservices for the MVP.

## Required decisions after clarification

Define deployment topology, authentication method, API versioning, async-job needs, observability, and the AI boundary only after requirements and integrations are known.

## EV fleet architecture proposal

Use a modular monolith: React/TypeScript dashboard → FastAPI `/api/v1` → fleet, delivery, routing, charging, optimization, recommendations, and metrics modules → PostgreSQL/PostGIS. Add a worker only if optimization latency requires it. Keep routing and charging providers behind adapters with fixture fallback.

The API retains asynchronous run semantics (`202 Accepted` and persisted states), but a distributed optimization worker is not required for the MVP. Start with a bounded in-process executor for the small deterministic demo; introduce a worker only after measured latency, concurrency, restart durability, cancellation, or resource isolation requires it.

### Optimization methodology

Use deterministic conventional optimization rather than assuming AI/ML: feasibility pre-check → candidate vehicle assignment → route candidates → SOC simulation → charging schedule → repair/local improvement → multi-objective scoring. Hard constraints include vehicle availability, payload, time windows, shift/depot rules, usable battery/reserve, connector compatibility, station capacity/hours, and service duration. Soft objectives prioritize on-time completion, then energy/distance, charging wait/congestion, charging-event count, and a documented battery-wear proxy. Weights require approval.

Decision variables are delivery-to-vehicle assignment, stop order, route candidate, charging station, charge interval, and target SOC. The optimizer must return assignments, routes, charging events, metrics, warnings, and infeasible/unassigned reasons. A fully joint solver is deferred; the interface should permit replacement later.

### Recommended stack

Python/FastAPI/Pydantic, PostgreSQL/PostGIS, OR-Tools or comparable solver, React/TypeScript, charting and map/schematic libraries, and a lightweight worker if needed. This is a proposal, not an approved implementation decision.

OR-Tools CP-SAT is preferred for coupled assignment, interval, no-overlap, and cumulative charging constraints; OR-Tools Routing may handle stop sequencing. Scale energy/time to bounded integers such as Wh and minutes. Greedy/local search is the deterministic baseline and bounded repair mechanism, not the sole optimizer.

## Phase 2 foundation configuration

The prototype uses one operating day, 20 EVs, 50 deliveries, 5 charging stations, 15-minute slots, configurable 20% minimum reserve, no delivery splitting, required depot return, connector-level capacity, deterministic fixture integrations, and roles `dispatcher`, `fleet_manager`, and `viewer`. These are configurable prototype defaults, not immutable business rules.

The foundation exposes no optimization behavior yet. It must only establish module boundaries, persistence, validation scaffolding, health checks, and reproducible seed data.
