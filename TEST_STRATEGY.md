# Optimization Test Strategy

## Status

Phase 1.6 design only; no tests have been executed.

## Test layers

- Unit: energy, SOC, charging duration, validation, objective normalization, and metric formulas.
- Solver/component: assignment, route choice, charger scheduling, conflict repair, infeasibility, deterministic tie-breaking.
- Integration: scenario snapshot → run → persisted plan → metrics; API state transitions and provider adapters.
- E2E: load fixture → validate → optimize → inspect assignments/routes/SOC/charging → review → dashboard.
- Security/non-functional: authorization, limits, timeouts, accessibility, and bounded job execution.

## Deterministic scenarios

Cover single feasible delivery, payload selection, overlapping delivery windows, battery-limited vehicle, charging-required route, charger contention, alternative station choice, deadline trade-off, multi-delivery sequencing, fully infeasible case, empty scenario, invalid inputs, boundary SOC, planning-horizon charging, and priority handling.

## Invariants

- Each delivery is assigned at most once.
- No vehicle has overlapping work.
- No feasible result violates payload, time, SOC reserve, connector, station, or operating-hour constraints.
- SOC remains within capacity and reserve bounds.
- Charging does not decrease SOC and never overlaps on a connector.
- Unserved work has a reason code.
- Persisted metrics reconcile with route and charging events.
- Identical input snapshot, configuration, model, solver version, and seed produce identical results or documented equivalent results.

## Baseline

Use a deterministic first-feasible dispatch: sort by earliest deadline, priority, stable ID; choose the first feasible vehicle; select the shortest deterministic route; select the first feasible compatible charger; charge at the earliest feasible time. Use the same input data, energy model, reserve, station availability, and hard constraints as the optimizer.

Compare deliveries completed, on-time rate, lateness, distance, energy, energy/km, sessions, charging duration/wait, station utilization, minimum SOC, violations, objective score, runtime, and solver status. Report absolute values and deltas; never claim improvement without measured identical-scenario evidence.

## Release gates

- Zero hard-constraint violations in feasible results.
- Explicit `PARTIAL`/`INFEASIBLE` status and reasons.
- Critical deterministic scenarios pass.
- Property/invariant tests pass.
- Metrics reconcile within approved rounding tolerance.
- Solver timeout/provider failure is controlled.
- Baseline comparison is reproducible.
- Runtime is measured against an approved scenario size.
