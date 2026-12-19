# Metrics Definitions

## Status

Phase 1.6 proposal. Metrics must be approved and calculated from persisted plan events.

| Metric | Formula | Unit | Required source data |
|---|---|---|---|
| Total fleet energy | `Σ route-segment traction energy` | kWh | Route legs and energy model |
| Average energy/km | `total traction energy / total distance` | kWh/km | Route legs; null when distance is zero |
| Battery utilization | `Σ energy discharged / Σ usable capacity available for scheduled operation` | % | SOC/route events, vehicle battery specs |
| Vehicle utilization | `active operating time / available operating time` | % | Availability windows and plan intervals |
| Charging efficiency | `energy stored in battery / energy drawn from grid` | % | Charging sessions with grid and stored energy; label estimated if unavailable |
| Station utilization | `occupied connector time / available connector time` | % | Connector calendars and operating windows |
| On-time delivery rate | `deliveries completed by deadline / all scheduled deliveries` | % | Delivery deadlines and completion timestamps |
| Total charging time | `Σ charging-session duration` | minutes | Planned or actual charging sessions |

## Rules

- Keep operational metrics separate from optimization objective components.
- Distinguish planned, estimated, and actual values.
- Define zero denominators as null/not applicable or zero according to the approved product policy; never throw or silently fabricate a rate.
- Reconcile dashboard totals to route legs and charging-session records, not only optimizer summary fields.
- Show units, period, filters, and source freshness on the dashboard.

## Optimization-only metrics

Objective score, normalized components, lateness penalty, charging-wait penalty, number of sessions, unassigned-delivery penalty, solver runtime, solver status, and optimality-gap/feasible-with-time-limit status are optimization diagnostics, not operational KPIs.
