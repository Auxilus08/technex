# Project Brief

## Status

Phase 1.5 complete; planning and requirements analysis only. No application implementation has started.

## Available problem context

The challenge is to coordinate logistics delivery demand, EV fleet capacity, battery energy, routes, and charging resources. Poor coordination causes energy waste, battery wear, late/infeasible deliveries, and charger congestion. The platform must turn vehicle, battery, delivery, route, and station data into explainable assignments, efficient routes, practical charging schedules, and fleet analytics.

## Known requirements

- Establish a coordinated, multi-agent workflow.
- Maintain the root planning documents listed in the request.
- Separate analysis, design, implementation, integration, testing, and demo phases.
- Avoid simultaneous edits to shared files.
- Produce a working, testable, maintainable solution once the product problem is known.
- Stop before implementation pending human approval of the planning baseline.

## Target users and pain points

- Fleet operations manager: needs feasible plans and fleet-wide energy visibility.
- Dispatcher/route planner: needs conflict resolution, alternatives, and infeasibility reasons.
- Sustainability/energy manager: needs energy, battery-utilization, and charging-efficiency metrics.
- Driver/vehicle operator: potentially needs assigned route/charging instructions; not MVP.

## Explicit requirements

Build a software EV fleet optimization platform; use vehicle records, battery specifications, delivery schedules, route data, and charging-station information; recommend vehicle-to-delivery assignments, efficient routes, and practical charging schedules; and provide a centralized dashboard for fleet-wise energy consumption, battery utilization, and charging efficiency.

## Inferred requirements

Validate inputs, enforce battery/capacity/time/charger feasibility, identify unassigned work, preserve draft versus confirmed plans, expose rationale, and recalculate after material changes. These are necessary for a usable product but are not directly stated by the challenge.

## MVP boundary

One depot/region, one planning horizon, a manageable synthetic dataset, static or fixture station data, deterministic route/energy estimates, staged optimization with feasibility checks, human review, and centralized dashboard metrics. The MVP is decision support, not autonomous vehicle or charger control.

## Optional enhancements

Real-time telemetry, live traffic, multi-depot planning, driver app, charger reservations/control, tariffs, carbon optimization, predictive degradation, demand forecasting, and notifications.

## Current assumptions

Architecture, schema, API, and optimization recommendations remain provisional until human approval; they are now grounded in the supplied EV fleet problem statement.

## Unresolved questions

1. What fleet size, delivery volume, and planning horizon must be supported?
2. What battery-reserve policy, energy model, and charging-efficiency formula are approved?
3. Which objectives have priority and what are the approved hard/soft constraints?
4. Are live routing/station APIs required, or are fixtures acceptable for the demo?
5. What authentication, roles, deployment target, judging rubric, and performance targets apply?

## Consolidated phase-1 findings

The Product, Architecture, Frontend, QA, and Integration reviews support one end-to-end planning journey with validated input, explainable output, safe failure handling, documented contracts, reproducible demo data, and targeted automated tests. A modular monolith with a browser client, versioned HTTP API, relational persistence, and isolated routing/charging adapters is the leading architecture proposal; it is not yet approved.

## Approval gate

Human approval is required for the MVP, hard/soft constraints, objective priorities, battery reserve, metric formulas, synthetic-data assumptions, technology stack, and live-integration scope.
