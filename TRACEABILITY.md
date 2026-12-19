# Requirements Traceability Matrix

Priority: M = mandatory from statement; I = inferred for a usable MVP; O = optional enhancement.

| ID | Requirement | Feature | Responsible module | Dependencies | Acceptance criteria | Validation | Priority |
|---|---|---|---|---|---|---|---|
| R-01 | Build a software EV fleet optimization platform | End-to-end planning workflow | API, Optimization, Dashboard | Approved MVP | Scenario loads, optimizes, reviews, and displays | E2E smoke test | M |
| R-02 | Use vehicle records | Vehicle management/import | Fleet | Vehicle schema | Valid vehicles are stored and selectable | API/integration tests | M |
| R-03 | Use battery specifications | Battery-aware feasibility | Fleet, Optimization | Capacity/SOC/consumption definitions | Invalid battery values rejected; SOC tracked | Unit/property tests | M |
| R-04 | Use delivery schedules | Delivery input and time windows | Delivery | Delivery schema | Deliveries include location, load, window, priority as available | Fixture validation | M |
| R-05 | Use route data | Route candidates and energy estimates | Routing | Route source and units | Route has ordered stops/geometry, distance, duration, energy | Contract tests | M |
| R-06 | Use charging-station information | Station/connector model | Charging | Station dataset/provider | Power, compatibility, availability, freshness represented | Schema tests | M |
| R-07 | Recommend vehicle-to-delivery assignments | Assignment recommendations | Optimization | Fleet, delivery, route inputs | Assigned deliveries satisfy all hard constraints | Solver tests | M |
| R-08 | Recommend efficient routes | Energy-aware route alternatives | Routing, Optimization | Route data and energy model | Results expose distance/time/energy and rationale | Scenario comparison | M |
| R-09 | Recommend practical charging schedules | Charging timeline | Charging, Optimization | SOC, route, station capacity | No connector overlap; charging is reachable and in-window | Constraint tests | M |
| R-10 | Provide a centralized dashboard | Dashboard and planning views | Frontend, Metrics | Completed run and definitions | Dashboard shows linked scenario/recommendations | E2E/UI tests | M |
| R-11 | Show fleet-wide energy consumption | Energy KPI/drilldown | Metrics, Frontend | Route energy estimates | Total reconciles to independent calculation | Metric reconciliation | M |
| R-12 | Show battery utilization | SOC/utilization KPI | Metrics, Frontend | Battery/SOC history | Formula is documented and filter-consistent | Unit/UI tests | M |
| R-13 | Show charging efficiency | Charging KPI | Metrics, Frontend | Charging energy model | Formula and units documented and reconciled | Unit/UI tests | M |
| R-14 | Coordinate demand, energy, battery, charging | Feasibility/conflict detection | Optimization | All core entities | Unassigned work and charger conflicts explicit | Edge-case suite | M |
| R-15 | Validate operational inputs | Import/validation feedback | API, Database | Canonical schemas | No invalid record silently affects a run | Negative tests | I |
| R-16 | Preserve human review | Draft/review/publish workflow | Recommendations, Frontend | Versioned run | Recommendations reviewed before publish | Workflow E2E | I |
| R-17 | Explain recommendations/infeasibility | Warnings and rationale | Optimization, Frontend | Constraint results | Warning identifies cause and affected entity | Contract/UI tests | I |
| R-18 | Recalculate after material changes | Re-optimization/versioning | Optimization, API | Snapshots and versions | Stale results are invalidated or versioned | Integration tests | I |
| R-19 | Support a reproducible demo | Synthetic data and fixture mode | Database, Integration | Seed data/providers | Clean setup produces documented scenario | Demo rehearsal | I |
| R-20 | Real-time telemetry/traffic/degradation | Live/predictive extensions | Integrations, future ML | External providers/data | Explicitly out of MVP unless mandated | Future spike | O |
