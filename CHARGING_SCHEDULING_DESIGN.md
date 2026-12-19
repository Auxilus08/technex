# EVOLVE Charging Scheduling Design

## Status and responsibility split

This document contains the implemented Phase 4.3 deterministic availability and
capacity-validation contract as well as the future modular-monolith scheduler
design. The deterministic charging simulator owns physical calculation; the
Phase 4.3 validator owns fixed-session coexistence checks. The CP-SAT
selector chooses among fixed simulator-backed vehicle patterns. Neither component
silently relaxes a hard constraint.

## Implemented Phase 4.3 validator

`validate_station_capacity()` accepts immutable station, connector, vehicle
availability and proposed-session snapshots. It does not move, prioritize,
split or reschedule sessions. It returns `CapacityValidationResult` with
`FEASIBLE`, `UNAVAILABLE`, `INFEASIBLE` or `INVALID_INPUT`, structured
connector/vehicle/availability/power diagnostics, and sorted event-boundary
capacity intervals. The result carries the stable validator model version
`charging-capacity-v1` for audit and persistence boundaries.

Intervals are half-open `[start, end)`. A session ending exactly when another
starts is valid; any positive overlap conflicts. All timestamps must be
timezone-aware. Connector and vehicle availability windows must contain the
whole session. Maintenance, reservation and unavailable blocks conflict on
any positive overlap. Duplicate session IDs, duplicate connector IDs,
duplicate vehicle IDs,
duplicate reservations, malformed intervals and incomplete variable-power
profiles are invalid input.

Station capacity is evaluated at every sorted session/profile start and end
event. For each elementary interval, the validator sums the active session
station-side power values from their constant power segment and compares the
sum with the station capacity using a caller-supplied kW tolerance. It never
replaces a variable profile with an average. Every connector must independently
declare a finite, positive rated power and an explicit power basis matching the
station/session basis; missing, malformed or mismatched connector power data is
`INVALID_INPUT`. A valid session exceeding a connector rating is
`INFEASIBLE`. Known connector incompatibility is also `INFEASIBLE`, while a
missing, closed or blocked connector remains `UNAVAILABLE`.
If a proposal has both an unavailable connector and an incompatibility, the
validator deterministically reports both diagnostics and gives
`UNAVAILABLE` precedence because infrastructure availability cannot be
established.

The scheduler consumes a read-only planning snapshot and returns a proposed
schedule. Persistence, approval and API behavior are outside this document.

## Phase 4.4.1 approved formulation

The authoritative mathematical contract is
CHARGING_SCHEDULING_FORMULATION.md. It supersedes the older variable sketch
below. The MVP is a simulator-backed candidate-selection model:

- deterministic candidate generation calls the Phase 4.2 simulator for each
  compatible vehicle, obligation/checkpoint, connector, start slot, and SOC
  state;
- CP-SAT selects one binary activation variable per validated candidate or
  complete validated vehicle pattern;
- candidate interval, station-side power profile, stored/station/grid energy,
  SOC transition, curve version, power basis, and provenance are fixed data;
- vehicle and connector non-overlap, availability, reservations, station
  capacity, horizon, and route checkpoints are hard constraints;
- sequential lexicographic solves prioritize operational obligations and
  unserved energy before cost, delay, session count, or optional wear;
- exact simulator, Phase 4.3 capacity-validator, and Phase 3 route/energy
  re-simulation are mandatory publication gates.

The old sketch must not be implemented as written: start, duration, energy and
power are not independent CP-SAT variables, and a global one-session-per-
vehicle constraint is not valid. Sequential sessions require a validated
SOC/checkpoint state graph or complete per-vehicle patterns. See the
formulation for integer scaling, 15-minute slot semantics, conservative
station-side envelopes, solver statuses, and the full adversarial matrix.

> Archival warning: all subsequent legacy scheduling equations and objective
> sketches in this document are historical context only. They are superseded
> by the formulation above and must not be translated into implementation.

## Phase 4.4.2.1 — implemented candidate-pattern foundation

`backend/app/charging/candidates.py` implements the first scheduler slice:
immutable candidate-generation contracts and deterministic, bounded generation.
It remains below the optimizer boundary. The generator enumerates sorted UTC
grid starts and compatible connectors, calls the Phase 4.2 simulator with the
current SOC state, retains exact simulator traces/results, and emits either a
single validated session or an ordered SOC-contiguous multi-session pattern.
It does not move sessions, choose among alternatives, or implement CP-SAT.

The policy versions are `charging-candidate-policy-v2`,
`charging-scheduler-grid-v1`, and `charging-scheduler-v1`. The default bounds
are 96 start slots, 32 alternatives per opportunity, two sessions per pattern,
and 64 patterns per vehicle. Bound hits are explicit `LIMIT_REACHED` results;
the library is not complete outside those declared bounds.

Accepted sessions carry immutable provenance, exact half-open timestamps,
initial/final SOC, simulator accounting, a contiguous station-side power trace,
and route evidence. They are checked through the Phase 4.3 validator against
availability, blocks, fixed sessions and capacity. Cross-candidate resource
conflicts are not rejected during generation because the selector checks them. Stable canonical IDs and signatures make output
ordering and deduplication independent of input order. Missing route context is
reported as unresolved/unavailable according to policy and never silently
published as route-feasible.

Candidate generation validates each pattern against fixed resources. The
selector below checks cross-pattern conflicts. Schedule extraction, persistence
and API integration remain planned work.

## Phase 4.4.2.2 — CP-SAT hard-constraint selection

`backend/app/charging/selection.py` now provides an independent domain-level
CP-SAT selection boundary. It consumes complete candidate patterns and creates
only binary pattern-selection variables. It normalizes candidates by stable ID,
enforces one pattern per vehicle, mandatory obligation ownership, connector and
fixed-session non-overlap, and conservative station-side static-capacity
constraints. It never recalculates charging physics or introduces free SOC,
energy, duration, or power variables.

The selection result includes selected pattern IDs, typed solver status,
runtime, model version, solver version, and diagnostics. It is not a published
schedule. Phase 4.4.2.3 is reserved for objectives and deterministic
optimization. Final re-simulation, capacity and route publication checks,
persistence and API integration are later gates.

### Phase 4.4.2.2-C contract changes

Selection v2 requires the originating ChargingOpportunity on generated sessions,
explicit owners for requested mandatory IDs and fixed_connectors evidence for
fixed sessions. Old generated libraries must be regenerated. Station power
uses simulator piece peaks, with exact event boundaries within the 15-minute
grid. Both fixed and selected sessions occupy half-open intervals. Fixed
bookings require positive duration. An already-satisfied target produces a
zero-duration candidate with no occupancy. See the formulation for validation,
identity, integer bounds, and status semantics.

## Scheduling snapshot

The snapshot must include:

- vehicle ID, availability windows, current SOC observation and usable battery
  capacity;
- vehicle charging limits, compatible connector modes/types and charging-curve
  version;
- station operating windows, connectors, connector status and rated power;
- station shared-power limit and power basis; missing capacity blocks publication;
- required SOC before the next departure, delivery windows/deadlines and route
  energy requirements from the Phase 3 engine;
- existing reservations and their time intervals;
- model/configuration versions and provenance for every derived candidate.

The current master-data schema provides battery capacity/reserve/optional
maximum charge power, vehicle states/availability, stations and connector
type/rated power/status. It does not yet persist a charging mode, curve,
station shared-power limit, reservations or explicit loss model. These are
design gaps for a later schema/API phase, not assumptions to be hidden in the
MVP.

The validator is intentionally independent of those ORM models. Future
adapters must build immutable snapshots and preserve source/version and
freshness metadata before calling it.

## Historical pre-4.4.1 variable sketch (archival; do not implement)

The following section is retained only for design history. It is not an
approved contract and conflicts with Phase 4.4.1 in its free energy variables,
single-session equation, weighted objective, optional unknown station capacity,
and 5-or-15-minute wording. Implementers must use
CHARGING_SCHEDULING_FORMULATION.md exclusively.

Use a bounded candidate set rather than a variable for every possible station
and time instant:

```text
x[v,c,k] ∈ {0,1}       vehicle v uses connector c for candidate session k
s[v,c,k] ∈ Z          start slot
d[v,c,k] ∈ Z≥0        occupied slot count
e[v,c,k] ≥ 0          battery-stored energy delivered
q[v,c,k] ≥ 0          station-delivered energy
a[v,c,k] ∈ {0,1}      session is activated
```

Candidate `k` contains a deterministic simulated duration/energy envelope for
the requested target and a reference start window. If variable-duration
charging curves cannot be linearized faithfully, CP-SAT selects a candidate
from simulator-generated alternatives rather than approximating physics with
an unverified constant rate.

## Hard constraints

For each vehicle and charging operation:

```text
Σ(c,k) a[v,c,k] ≤ 1       # at most one simultaneous session
start[v,c,k] ≥ vehicle_available_from[v]
end[v,c,k] ≤ vehicle_available_until[v]
end[v,c,k] ≤ next_delivery_departure[v]
SOC_before_departure[v] ≥ required_soc[v]
```

Connector exclusivity uses optional intervals and `NoOverlap` for every
connector. Station operating windows and connector outages remove or bound
candidate intervals. A vehicle's travel, service and delivery windows impose
precedence constraints; charging cannot overlap a vehicle activity interval.

For a station with shared capacity `P_station`, use time slots or a
piecewise-constant power profile:

```text
Σ active sessions at station s in slot t P_session[v,c,k,t]
    ≤ P_station[s,t]
```

If a station has no declared shared capacity, the model must not invent one;
it may enforce connector capacities and mark station-level concurrency as
unknown, or reject scheduling until the station contract is complete. A
connector's rated power remains an upper bound, not the scheduled actual
power.

Energy and SOC constraints are based on simulator output, including battery
stored energy and losses, not merely connector ratings:

```text
SOC_after = SOC_before + e[v,c,k] / usable_capacity[v]
e[v,c,k] ≥ required_battery_energy[v]
```

The final acceptance step re-simulates each selected session and the complete
route/charge chain. A solver-feasible approximation is never published until
the deterministic simulator confirms it.

## Objective and infeasibility policy

The lexicographic objective is:

1. minimize unassigned deliveries or failed required charge targets;
2. minimize hard-constraint violations, which must remain zero in a published
   feasible schedule;
3. minimize delivery lateness when the operating mode allows soft lateness;
4. minimize grid energy and route energy;
5. minimize charging wait and session count;
6. minimize a clearly labelled wear proxy only when its inputs are available.

The optimizer may use a diagnostic relaxation model with explicit high-penalty
slack variables, but that result must be labelled `DIAGNOSTIC_INFEASIBLE` and
must never be presented as a feasible plan. A normal solve returns explicit
`FEASIBLE`, `PARTIAL`, `INFEASIBLE`, `INVALID_INPUT` or `UNKNOWN` status with
reasons and rejected-candidate diagnostics. The lifecycle must also
distinguish `UNAVAILABLE` (required data/resource is unknown or unavailable),
`FAILED` (solver/execution/persistence failure) and `CANCELLED` from physical
infeasibility. `COMPLETE_FEASIBLE` means every hard charging obligation in the
published scope is met; it does not by itself mean every delivery is assigned
or that actual telemetry exists.

Canonical mapping is: malformed request → `INVALID_INPUT`; missing/stale
required asset or reservation data → `UNAVAILABLE`; valid known constraints
with no satisfying schedule → `INFEASIBLE`; some permitted obligations
satisfied in explicit best-effort mode → `PARTIAL`; all published hard
charging obligations met → `COMPLETE_FEASIBLE`; solver/runtime failure
→ `FAILED`; deliberate stop
before a result → `CANCELLED`. `FEASIBLE` is an internal predicate, not a
replacement for the completion state.

## Simulator versus optimizer

The simulator owns:

- AC/DC boundary conversion and efficiency;
- charging-curve interpolation and taper;
- vehicle, battery, connector and station power limits;
- SOC integration, target clamping and energy/loss accounting;
- invalid specification and partial/interrupted session diagnostics.

The optimizer owns:

- assignment of vehicles to candidate connectors/sessions;
- discrete start times and occupancy intervals;
- vehicle availability and delivery precedence;
- connector `NoOverlap` and station shared-capacity constraints;
- candidate pruning, objective ordering and solver time limits.

The optimizer must not reimplement charging physics in a second formula. It
may use simulator-generated candidate envelopes and then invoke the simulator
again for final acceptance.

If a candidate contains both duration and energy, its simulator-derived
relationship must be retained. CP-SAT may select among simulator-generated
alternatives or enforce a conservative integer relationship such as
`stored_energy_wh <= effective_stored_power_w × duration_s / 3600`; duration
and energy must never be independent free variables. Use one planning epoch,
bounded integer Wh and conservative slot rounding. Exact timestamps and
full-precision energy are checked again by the simulator.

## Time discretization and concurrency

The MVP uses the versioned 15-minute planning slot, with all
intervals represented as half-open `[start, end)`. Physical simulation may
use finer subintervals when a curve breakpoint or target is reached. A session
that starts or ends between planning slots must be conservatively rounded in
the scheduling model and checked at exact timestamps by the simulator.

Shared station power is piecewise constant over planning slots. If a charging
curve changes within a slot, the candidate must either split the slot or use a
conservative envelope; it must not silently retain the old rate.

## Edge-case handling

| Case | Scheduler result |
|---|---|
| Incompatible connector | Candidate rejected with typed reason |
| Connector unavailable/outage | Candidate rejected; intervals are never silently clipped |
| Station unavailable | Candidate rejected |
| Battery already at target | Served zero-energy obligation with no resource interval; a physical plug event requires a separate positive-duration candidate |
| Target above 100% | Invalid request |
| Insufficient time | Candidate rejected as `INSUFFICIENT_TIME` |
| Insufficient station power | Recompute duration if physics supports it; otherwise reject |
| Shared-capacity conflict | CP-SAT conflict or alternate candidate |
| Partial/interrupted charging | Store partial result; cannot satisfy a hard SOC requirement |
| Missing curve/specification | Reject or use explicit configured fallback; record assumption |

No fallback may turn a missing charger capability into a measured capability.

## Route and reachability checkpoint

Charging opportunities are generated only at route checkpoints the vehicle
can reach under the accepted Phase 3 simulation. Each checkpoint retains SOC
and stored energy on arrival, travel time/detour energy, minimum arrival
reserve, station access/dwell time, and energy/SOC required for the next
activity or depot. A station behind an energy-deficit leg is not a repair after
the fact; that candidate is unreachable and the full route/charge chain is
re-simulated from the prior feasible checkpoint.

Route refinement may replace a candidate only by generating a new coupled
candidate and re-solving affected assignment, timing and charging constraints.
An independent post-processing charging refinement must not invalidate earlier
route or delivery feasibility.

Reachability rejection reasons are typed and include
`INSUFFICIENT_ARRIVAL_SOC`, `ENERGY_DEFICIT_BEFORE_STATION`,
`STATION_DETOUR_INFEASIBLE`, `INSUFFICIENT_DWELL_TIME`,
`NEXT_ACTIVITY_UNREACHABLE` and `MISSING_ROUTE_OR_STATION_DATA`.

## Time and delivery semantics

All scheduling timestamps are converted to a timezone-aware planning epoch.
The MVP requires a declared planning timezone and date-specific operating
windows; time-only database fields are not sufficient for overnight or
daylight-saving-safe scheduling. A delivery hard window is interpreted as a
service-completion bound: service starts no earlier than the window start and
includes the declared service duration. Preferred deadlines are soft
objectives only where the delivery mode permits lateness; hard window ends
remain hard constraints.

## Future implementation sequence

1. Add adapters for the existing master data and document required schema
   additions without mixing persistence into the simulator.
2. Generate bounded charging candidates from the simulator.
3. Add a CP-SAT schedule model with hard constraints.
4. Re-simulate and validate complete proposed plans.
5. Add API/persistence only after domain acceptance.
