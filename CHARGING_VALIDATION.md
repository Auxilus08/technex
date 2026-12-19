# EVOLVE Charging Validation Plan

## Status

Testing through Phase 4.4.2.2-C covers the simulator, availability, candidate
generation and hard CP-SAT feasibility selection. No CP-SAT
scheduling optimization, database migration, API endpoint, or empirical
charging validation has been performed.

## Validation layers

The implemented simulator uses analytical integration for piecewise-linear
battery-side curves. Each interval is bounded by a curve breakpoint, a
constant effective-power crossing or the requested session end. The default
native-unit tolerances are SOC `1e-12`, energy `1e-12 kWh`, power `1e-10 kW`
and time `1e-9 s`; no random sampling or external service is used.

### Contract validation

Reject malformed requests before simulation:

- non-finite or negative capacity, power, energy, duration or SOC values;
- target SOC outside `[0, 1]` or below initial SOC;
- empty/duplicate curve points, non-increasing SOC points, non-positive curve
  power, missing curve source/version;
- missing AC/DC mode, connector type, efficiency boundary or required vehicle
  limit;
- invalid or timezone-naive scheduling instants at the adapter boundary;
- end before start, unavailable connector/station, and incompatible connector;
- shared station capacity below zero or inconsistent with connector metadata.

Malformed input is `INVALID_INPUT`, not an infeasible but valid session.
The future contract must separately represent `UNAVAILABLE` (missing or stale
asset/reservation data), `INFEASIBLE` (known valid inputs cannot satisfy the
request), `PARTIAL` (some requested work is represented but a hard obligation
is unsatisfied), `COMPLETE_FEASIBLE`, `FAILED` (execution/solver failure) and
`CANCELLED` (deliberate termination).

The canonical mapping is shared by session and schedule results: malformed
input is invalid; missing/stale required data is unavailable; known valid
constraints with no solution are infeasible; partial means an obligation is
unsatisfied; complete-feasible means every published hard obligation is met;
failed and cancelled describe execution lifecycle, not physical feasibility.

For the implemented session API, these names are `INVALID_INPUT`,
`UNAVAILABLE`, `INFEASIBLE`, `PARTIAL`, `COMPLETE`, `FAILED` and `CANCELLED`.
`COMPLETE_FEASIBLE` remains a future schedule-level name, not a session status.

### Physical simulation validation

Every simulated interval must satisfy:

```text
0 ≤ P_battery ≤ min(all applicable declared limits)
0 ≤ SOC_next ≤ 1
stored_energy_next = stored_energy_before + P_battery × dt / 3600
station_energy = battery_energy + loss
loss ≥ 0
```

The simulator must test constant-power cases against the closed form, then
test curve/taper cases against interval integration. It must verify no target
or capacity overshoot, monotonic SOC for charging, and exact zero-energy
behavior.

For AC, tests must show that onboard conversion efficiency separates
station-delivered and stored energy. For DC, tests must show the declared
station/battery boundary and reject ambiguous specifications. A connector's
rating must not bypass vehicle or battery acceptance limits.

### Scheduling validation

The implemented Phase 4.3 validator evaluates fixed proposed sessions only.
It uses half-open timezone-aware intervals, stable event ordering and exact
profile segments. It reports conflicts; it does not resolve them.
Each immutable result exposes validator model version `charging-capacity-v1`.

For every proposed schedule, independently verify:

- each session uses a compatible available connector;
- connector intervals do not overlap;
- vehicle activity and availability windows are respected;
- station operating windows are respected;
- shared station power is not exceeded in every slot/subinterval;
- target SOC is reached before the required departure/deadline;
- the exact deterministic simulator accepts each selected session;
- the full route/charging chain remains reserve-feasible after re-simulation.

Phase 4.3 independently validates every connector's finite positive rated power
and explicit `PowerBasis`, requiring consistency with station and session power
bases. Duplicate vehicle identifiers are rejected as malformed snapshot input.
Known incompatibility or a session above a valid connector rating is
`INFEASIBLE`; missing, closed, reserved or maintenance-blocked infrastructure
is `UNAVAILABLE`.

## Required test matrix

| Area | Representative tests | Invariant or expected result |
|---|---|---|
| SOC request | target equal initial; target 1.0; target >1; initial > target | zero-energy success; invalid bounds rejected |
| Energy | constant power; taper; partial duration; interruption | stored + unserved = requested |
| Losses | AC efficiency; DC boundary; zero loss only when explicitly configured | upstream energy ≥ stored energy |
| Limits | vehicle, connector, station, battery curve each limiting | effective power equals minimum applicable limit |
| Curves | breakpoint, terminal taper, missing curve, fallback | deterministic interpolation; missing data explicit |
| Timing | insufficient time; exact boundary; end/start adjacency | rejection or valid half-open occupancy |
| Availability | station/connector outage, vehicle unavailable | typed diagnostic; no silent use |
| Competition | two vehicles/one connector; shared station cap | no overlap/capacity violation |
| Snapshot contracts | duplicate IDs; invalid connector power/basis; validator version | invalid input; stable audit identifier |
| Partial | interrupted session and follow-up session | partial is not hard-target feasible; follow-up starts from actual SOC |
| Reproducibility | repeated same snapshot and model version | byte/value-equivalent immutable result |
| Integration | Phase 3 route energy + charging + route continuation | route result is re-simulated and reserve status preserved |

## Invariants and numerical policy

The implementation uses documented native-unit tolerances for floating-point
comparisons, never equality of independently computed floats. SOC, energy,
time and power checks each use their corresponding model-configuration field.
The values are returned through the model version/configuration contract.

Rounding must occur only at presentation or scheduler-slot conversion. The
physical simulator retains full internal precision and returns explicit
unserved energy for any target that was not reached.

## Traceability

| Requirement | Design contract | Future test evidence |
|---|---|---|
| Vehicle/connector/station limits | `CHARGING_MODEL.md` effective-power equation | each-limit bottleneck tests |
| AC/DC losses | explicit boundary and efficiency fields | AC/DC energy-accounting tests |
| Curves | SOC-indexed piecewise curve | breakpoint/taper tests |
| Session occupancy | half-open intervals | adjacency and `NoOverlap` tests |
| Availability/deadlines | request and scheduling constraints | timing rejection tests |
| Shared capacity | station slot power inequality | competing-session tests |
| Partial charging | status and unserved energy | interruption/follow-up tests |
| Phase 3 integration | simulator/re-simulation boundary | end-to-end domain fixture |
| No false feasibility | typed statuses and final validation | infeasible schedule tests |
| Connector occupancy | `validate_station_capacity()` | overlap and adjacency tests |
| Availability blocks | connector windows and maintenance/reservation blocks | typed unavailable diagnostics |
| Shared capacity | event-boundary aggregate power | exact-boundary and variable-power tests |
| Determinism | sorted session IDs and event boundaries | reversed-input equality test |

Schedule-level tests must prove that a successful solver return is not
automatically `COMPLETE_FEASIBLE`: delivery coverage, charging obligations,
data completeness and execution status are separate assertions.

## Known limitations

No curve dataset, charger telemetry, temperature/SOH model, calibrated loss
model, station reservation history, or real-world charging validation is
available. Constant-power fallback is a caller-declared engineering
assumption. The scheduling discretization is an optimization approximation;
exact session timing and physics must be checked by the deterministic
simulator. Candidate generation must be coupled to route checkpoints and may
not use a post-hoc charge to erase an earlier Phase 3 energy deficit. This plan
does not claim production readiness.

Phase 4.2 test evidence is limited to deterministic unit tests in
`tests/energy/test_charging.py`. No charger telemetry, manufacturer curve
benchmark, FASTSim comparison, or real-world charging accuracy claim exists.

Phase 4.3 evidence is limited to deterministic unit tests in
`tests/energy/test_charging_availability.py`; no optimizer, reservation
database or production station telemetry has been validated.

## Phase 4.4.2.1 candidate-generation validation

Candidate generation is validated independently of schedule selection. Every
accepted `ChargingCandidateSession` must have aware UTC timestamps using
half-open `[start, end)` semantics; a simulator result interval, completion
status, SOC bounds and contiguous trace matching the candidate interval; and
requested battery energy equal to stored plus unserved energy. The trace must
also integrate to the reported battery and station-side energy within the
deterministic tolerance.

Connector compatibility, connector power basis/rating, vehicle availability,
station windows, maintenance, reservations and fixed sessions pass through the
Phase 4.3 validator. A multi-session pattern is ordered, non-overlapping, has
unique IDs, and has each next initial SOC equal to the preceding final SOC.

Rejected attempts expose typed classifications for invalid input,
incompatibility, unavailable infrastructure/vehicle, power/SOC/route
infeasibility, simulator failure and policy limits. A valid request with no
retained pattern is `NO_CANDIDATES`; malformed contracts are `INVALID_INPUT`;
and a bound hit is explicitly `LIMIT_REACHED`. Candidate alternatives may
conflict with one another; that is a future selection test, not an individual
candidate rejection.

Focused coverage includes deterministic output under reordered inputs,
provenance and timestamp validation, compatibility and availability blocks,
station capacity with fixed load, power/acceptance tapering, partial and
zero-energy behavior, SOC chaining, deduplication, bound reporting, route
evidence unresolved/infeasible states, simulator accounting, and exact-boundary
adjacency. These are deterministic unit tests only; no charger telemetry or
empirical performance claim is made.

## Phase 4.4.2.2-C selection validation

The CP-SAT selection module is tested independently of FastAPI, SQLAlchemy and
the database. Required hard-constraint coverage includes empty models,
duplicate pattern IDs, mandatory obligation infeasibility, deterministic
repeated execution, overlapping same-connector patterns, different connectors
over the shared station limit, and fixed-session conflicts. Candidate intervals
remain half-open; exact end/start adjacency is not an overlap.

Selection uses fixed simulator peaks. At each station and trace event,
the candidate station-side envelope is conservatively rounded upward to
watts, while static capacity is rounded downward. A power-basis mismatch,
missing capacity, non-finite power, horizon violation, duplicate identity, or
integer overflow is rejected before model construction. The model has no
objective beyond feasibility, so this milestone makes no cost, lateness,
unserved-energy, or wear claim.

Solver tests must distinguish optimal, feasible incumbent, infeasible,
model-invalid and unknown/timeout outcomes. A timeout without an incumbent
returns no selected patterns. OR-Tools is an environment dependency for actual
solver execution installed by the production manifest. Standard tests require
actual CP-SAT and fail if missing. Only a targeted runtime failure test
simulates SOLVER_UNAVAILABLE.

| Regression area | Evidence in tests/energy |
|---|---|
| Power envelopes | test_charging.py checks analytical taper energy, truncated pieces, AC/DC conversion, cap crossings and constant limits. test_charging_selection.py rejects 60 kW on 40 kW and permits 60 kW on 60 kW. |
| Obligations | Partial-only 32.75 kWh shortfall, mixed alternatives, owner conflicts, missing IDs, target and energy contradictions |
| Fixed resources | Same-port and global vehicle overlaps, connector evidence, cross-station identity, adjacency, profile transitions and zero-duration targets |
| Numeric and time inputs | Three 4e15 kW fixed loads, aggregate candidate overflow, fractional watts, invalid types, mixed offsets, horizon and connector windows |
| Identity | test_charging_candidates.py checks empty pattern ownership, stable order and snapshot scope |
| Solver | Parameter boundaries, input permutation, simulated runtime error and status mapping. Simulated statuses do not establish real timeout timing. |

## Phase 4.4.1 formulation validation

The design-only scheduler formulation is authoritative in
CHARGING_SCHEDULING_FORMULATION.md. It uses simulator-backed candidates, not
free CP-SAT charging-power or energy variables. Every candidate must preserve
the Phase 4.2 power basis, efficiency, curve, stored/station/grid energy
accounting, exact SOC transition, and provenance.

Formulation invariants:

- a candidate is simulated before entering CP-SAT and carries its exact
  half-open interval and station-side power trace;
- connector and station capacity use station-side power, never battery-side
  power or connector rating as actual usage;
- required energy is rounded upward, candidate energy credit downward, power
  limits downward, and occupancy outward for the integer model;
- vehicle and connector resources include fixed existing sessions and
  reservations;
- sequential sessions require a valid SOC/checkpoint transition; a later
  charge cannot erase an earlier Phase 3 route-energy deficit;
- hard physical, safety, availability, and capacity constraints are not
  objective penalties in the normal model;
- every selected plan is re-simulated exactly and passed through the Phase 4.3
  validator before publication.

The required formulation adversarial matrix covers shared connectors/station
capacity, incompatibility, maintenance/reservations, availability and horizon
boundaries, tapering, changing capacity, partial charging, timeout semantics,
route deficits, and simulator rejection. CP-SAT implementation tests belong to
Phase 4.4.2 and are not evidence for this design milestone.
