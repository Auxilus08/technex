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

## Milestone 2 — power feasibility and validation — implemented

- Add wheel-side motor mechanical output and battery-side discharge limits.
- Preserve requested trajectory energy; record, rather than clamp, shortfalls.
- Add typed statuses and simultaneous violation diagnostics.
- Add threshold, auxiliary-load, high-grade, and deterministic power tests.
- Document FASTSim comparison inputs, boundaries, and metrics.

## Milestone 3 — route input quality and uncertainty — implemented

- Add a typed route sample/input contract with explicit SI units.
- Validate timestamps, acceleration, grade, distance consistency and missing data.
- Preserve measured, estimated, derived, assumed and unavailable provenance.
- Classify route quality independently from physical feasibility.
- Make energy deficits infeasible even when reserve is zero.
- Add deterministic bounded scenarios and one-factor sensitivity analysis.
- Keep uncertainty ranges non-statistical and caller-bounded.
- Reject incomplete provenance and contradictory elevation/grade input.
- Preserve one documented distance basis through route normalization and output.
- Expose requested, actual, unserved and regenerative battery-energy accounting.

## Milestone 4 — energy engine acceptance and release readiness — accepted with caveats

- Verify the complete route-to-simulation-to-analysis pipeline.
- Verify energy, SOC, reserve, regeneration and power-feasibility invariants.
- Verify deterministic route/provenance, scenario and sensitivity contracts.
- Run the complete Python test, formatting, lint, type and compilation gates.
- Acceptance applies to the tested working tree, not an empirical accuracy claim.
- No FASTSim benchmark or real telemetry validation has been performed.
- Distance reconciliation tolerance remains caller-configurable.
- Sensitivity availability remains caller-declared.
- Scenario bounds remain engineering bounds, not calibrated statistical uncertainty.

## Future empirical validation — upcoming

- Add versioned synthetic drive-cycle fixtures with documented provenance.
- Investigate optional FASTSim comparison tooling outside runtime dependencies.
- Compare matched wheel/battery boundaries using MAE and RMSE.
- Add measured telemetry adapters only when data is available.

## Deferred

Charging schedules, connector contention, vehicle-to-delivery assignment, route
selection, dashboard metrics, battery degradation, database persistence, and API
endpoints remain outside this phase.

