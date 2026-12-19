# Phase 3 Plan

## Milestone 1 — implemented

- Pure Python energy domain under `backend/app/energy`.
- Immutable vehicle, battery, drive-cycle, provenance, interval, and result types.
- Longitudinal force model with grade and relative wind.
- Midpoint time integration.
- Bounded regenerative braking and SOC headroom.
- Reserve feasibility and explicit energy-deficit reporting.
- Deterministic unit, invariant, and regression-style tests.
- No database, API, frontend, routing, charging, assignment, or optimization changes.

## Milestone 2 — next review

- Decide whether explicit motor propulsion and battery discharge power limits
  are required for the MVP contract.
- Decide whether initial SOC below reserve remains invalid or becomes an
  explicit infeasible result.
- Add stable domain reason codes for reserve, deficit, and unknown power
  feasibility.
- Add scenario-level reserve override semantics only after product approval.

## Milestone 3 — validation

- Add versioned synthetic drive-cycle fixtures with documented provenance.
- Investigate optional FASTSim comparison tooling outside runtime dependencies.
- Compare matched wheel/battery boundaries using MAE and RMSE.
- Add measured telemetry adapters only when data is available.

## Deferred

Charging schedules, connector contention, vehicle-to-delivery assignment, route
selection, dashboard metrics, battery degradation, database persistence, and API
endpoints remain outside this phase.

