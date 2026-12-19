# API Contracts

## Status

Contract skeleton only; endpoints must not be implemented until the domain is defined.

## Contract rules

- Version externally visible APIs from the start, e.g. `/api/v1`.
- Use consistent JSON naming, pagination, timestamps, and error envelopes.
- Validate all input at the boundary and return stable machine-readable error codes.
- Authenticate and authorize every protected operation server-side.
- Make mutation semantics explicit: idempotency, optimistic concurrency, and retry behavior.
- Document request/response schemas in an executable format such as OpenAPI once endpoints are known.

## Baseline error envelope

```json
{
  "error": {
    "code": "stable_code",
    "message": "safe human-readable explanation",
    "details": {}
  }
}
```

## Pending inputs

Detailed role, authentication, provider, and real-time decisions remain pending approval; the core EV resource and optimization contracts are proposed below.

## EV API proposal

Resource groups: `/api/v1/vehicles`, `/deliveries`, `/charging-stations`, `/routes/preview`, `/optimization-runs`, `/recommendations`, `/plans`, and `/metrics`. Optimization requests contain planning horizon, entity scope, objective profile, minimum reserve, and data snapshot/version. Runs return `queued|running|completed|partial|failed|cancelled` and expose assignments, route/energy details, charging events, metrics, structured warnings, solver/data versions, and source/freshness metadata.

Use explicit units (`km`, `kWh`, `kg`, `minutes`, `%`) and distinguish planned, estimated, and actual values. Validate coordinates, quantities, time ordering, SOC range, connector compatibility, and references. Return infeasibility reasons; never silently drop deliveries or present partial results as fully feasible. Require review before publish and preserve draft/confirmed versions.

## Phase 1.6 run semantics

`OptimizationRun` is the execution record; `Plan` is the reviewed artifact; `Recommendation` is an explainable proposed action. Every run binds to an immutable snapshot.

```text
created → queued → running → completed → published
                         ├→ partial
                         ├→ infeasible
                         ├→ failed
                         └→ cancelled
```

`partial` means a valid result exists but some work is unsatisfied. `infeasible` means no complete feasible plan exists. `failed` means execution/infrastructure failure. Completed runs and published plans are immutable.

Add command semantics: `POST /optimization-runs/{id}/cancel`, `GET /optimization-runs/{id}/results`, `POST /plans/{id}/validate`, `POST /plans/{id}/publish`, and `POST /plans/{id}/archive`. Return `202 Accepted` for submitted runs. Enforce idempotency, optimistic concurrency, ownership, pagination, limits, and stable codes including `INFEASIBLE_PLAN`, `PARTIAL_PLAN`, `SOLVER_TIMEOUT`, `STALE_SNAPSHOT`, and `PUBLISH_VALIDATION_FAILED`.

Preserve asynchronous API states but start with a bounded in-process executor for the MVP if the approved scenario fits. Add a separate worker only when runtime, concurrency, restart durability, cancellation, or CPU/memory isolation requires it.
