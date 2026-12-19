# Database Plan

## Status

Provisional review; no schema is approved because the domain is unspecified.

## Default principles

- Use a relational database when entities, ownership, filtering, and integrity matter.
- Model users/actors, domain records, lifecycle status, timestamps, and audit metadata only when required by the product.
- Enforce ownership, uniqueness, foreign keys, and valid state transitions in the database and service layer.
- Use migrations committed with the application; never rely on ad-hoc production edits.
- Add indexes from measured query paths, especially foreign keys, status/time filters, and user-scoped lookups.
- Keep secrets and provider credentials out of database rows unless encrypted and explicitly required.

## Pending inputs

The product entities, retention policy, privacy classification, expected scale, reporting queries, and tenancy model cannot be selected without the problem statement.

## EV conceptual model

Core entities: `Vehicle`, `BatterySpec`, timestamped `VehicleState`, `Delivery`, `Route`, `ChargingStation`, `ChargingConnector`, `PlanningScenario`, `OptimizationRun`, `Assignment`, `ChargingEvent`, `MetricSnapshot`, and `RecommendationReview`.

Vehicles reference battery specifications; scenarios contain immutable input snapshots; assignments bind vehicles to ordered deliveries/routes; charging events bind vehicles to stations/connectors and intervals; metrics reference a run and planning period. Enforce unique IDs, foreign keys, nonnegative quantities, SOC in [0,100], valid coordinates/times, connector compatibility, and no overlapping charging intervals per connector.

Keep master records separate from historical state and metrics. Preserve run versions for reproducibility. Do not represent battery degradation as fact without data; a wear proxy must be labeled estimated.

## Synthetic demo data

Use 6–12 varied vehicles, 12–25 deliveries, 3–5 stations, route candidates, one charge-required route, one charger bottleneck, and one infeasible/warning case. Seed deterministic data separately from production data. Index run/scenario IDs, time windows, status, and geospatial columns; use migrations.

## Phase 1.6 schema validation

Separate master data, immutable scenario inputs, optimization execution, reviewed plans, route legs, charging sessions, and typed run metrics:

```text
Master data → scenario snapshots → optimization run → reviewed plan
            → assignments + route legs + charging sessions → run metrics
```

Add `vehicle_availability_windows`, `scenario_vehicles`, `scenario_deliveries`, `scenario_stations`, `scenario_connectors`, `plans`, and `route_legs`. Prefer `charging_sessions(session_kind=planned|actual)`. Fold simple review metadata into `plans`; defer multi-stop orders, multi-depot entities, generic metric storage, reusable route catalogs, and battery-degradation tables.

Store objective weights, solver configuration, model/algorithm version, input hash, random seed, and time limit on `optimization_runs`. Keep critical optimization fields typed; use JSONB only for provider-specific extensions.

## Phase 2 implementation subset

Implement master-data tables first: `battery_specs`, `vehicles`, `vehicle_availability_windows`, `vehicle_state_samples`, `deliveries`, `charging_stations`, and `charging_connectors`. Preserve scenario/run/plan/history tables in the design and migration plan, but do not fabricate optimization outputs or implement optimizer behavior in this phase.
