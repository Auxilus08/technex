# EVOLVE — Charging Scheduling Mathematical Formulation

## Status, scope, and authority

This is the authoritative mathematical formulation for the charging
scheduler. The final Phase 4.4.2.2-C section specifies current feasibility
behavior and supersedes earlier resource projections where noted.
Section 9 specifies
the proposed optimization contract. See the [review record](CHARGING_OBJECTIVE_REVIEW.md)
for worked examples and decisions. Optimization and publication remain
unimplemented. The existing
Phase 4.2 simulator and Phase 4.3 validator remain the physical and
infrastructure authorities.

The scheduler receives a validated immutable planning snapshot and fixed
route/charging obligations. Vehicle-to-delivery assignment and route
construction are upstream concerns in this milestone. A later joint optimizer
may add those decisions, but must not change the charging contracts here.

The MVP target is one operating day, one depot/region, 20 EVs, 5 stations and
12 connectors with deterministic synthetic data. Synthetic data must be
labelled synthetic; this document makes no empirical performance claim.

## 1. Modeling architecture

CP-SAT selects from a finite library of complete, simulator-backed per-vehicle
charging patterns.
It does not independently choose a continuous charging rate, duration, stored
energy, station energy, or SOC trajectory. Those quantities are fixed outputs
of `simulate_charging_session()` for a candidate's complete input state.

This is required because the accepted simulator has SOC-dependent,
piecewise-linear curves, AC/DC boundary conversion, efficiency losses, and
interacting power limits. A free CP-SAT energy variable could claim a target
that the simulator cannot deliver.

```
validated snapshot and route checkpoints
  → deterministic candidate generation
  → Phase 4.2 simulation for every candidate
  → conservative integer/resource projection
  → CP-SAT candidate selection
  → exact Phase 4.2 re-simulation from chained SOC states
  → Phase 4.3 capacity validation
  → route/energy re-simulation and human-review result
```

Candidate generation is not an optimizer. It enumerates bounded, physically
simulated session arcs, chains compatible arcs into complete per-vehicle
patterns, and rejects invalid or unavailable alternatives before CP-SAT sees
them. Pattern selection is the MVP model; an explicit state-flow CP-SAT model
is deferred until a separate formulation revision.

## 2. Notation and sets

| Symbol | Meaning |
|---|---|
| `V` | vehicles in the immutable snapshot |
| `S` | charging stations |
| `C_s` | connectors belonging to station `s` |
| `O` | charging obligations/checkpoints from the upstream route stage |
| `owner(o)` | unique upstream vehicle assigned to obligation `o` |
| `K` | simulator-valid candidate sessions |
| `K_v`, `K_o`, `K_c` | candidates for vehicle `v`, obligation `o`, connector `c` |
| `T` | integer planning slots in the horizon |
| `A_v` | fixed vehicle activity intervals: travel, service, existing charging |
| `R_c` | fixed connector reservations/maintenance intervals |
| `E_s` | fixed existing station sessions and station-side power |
| `H=[h_0,h_1)` | timezone-aware planning horizon |

A candidate `k ∈ K` has one vehicle, station, connector, exact half-open
interval `[a_k,b_k)`, obligation label, simulator initial SOC state, and
simulator result. It is not a free tuple of decision variables.

Fixed candidate attributes are:

```
vehicle(k), station(k), connector(k), obligation(k)
start(k), end(k), exact_duration_s(k)
soc_before(k), soc_after(k)
stored_energy_kwh(k), unserved_energy_kwh(k)
station_energy_kwh(k), grid_energy_kwh(k), charging_loss_kwh(k)
power_basis(k), curve_model_version(k), simulator_model_version(k)
station_power_trace(k), provenance(k), assumptions(k)
```

The candidate identity includes vehicle, obligation/checkpoint, station,
connector, exact start, requested target/energy, initial-SOC state or bucket,
and relevant model/provenance versions. A candidate simulated from one SOC
state cannot be reused after another session changes that SOC.

## 3. Required inputs and validation

All inputs are fixed parameters, not decisions. They arrive in an immutable
snapshot with source, freshness, and model provenance.

| Input | Unit/meaning | Required policy |
|---|---|---|
| Vehicle, station, connector, obligation IDs | stable non-empty identifiers | Required and unique within each collection; duplicates invalid |
| Usable battery capacity `B_v` | kWh stored battery energy | Finite and positive; authoritative vehicle/battery source |
| Initial SOC/state | fraction `[0,1]` and checkpoint state | Required and consistent with candidate simulator state |
| Target/minimum SOC | fraction `[0,1]` | Required for a hard obligation; invalid outside bounds |
| Acceptance limits and charging curve | kW at declared boundary; SOC fractions | Required where simulation needs them; finite, monotone, versioned |
| Compatible connector types/modes | typed compatibility set | Required; incompatibility rejects a candidate |
| Vehicle availability/activity | timezone-aware intervals | Required; whole proposed interval contained and non-overlapping |
| Station windows/status | timezone-aware `[start,end)` | Required; whole proposed interval contained |
| Connector rating and `PowerBasis` | kW at `GRID_INPUT` or `BATTERY_OUTPUT` | Required, finite, positive, basis-consistent |
| Connector blocks/reservations | timezone-aware `[start,end)` | Known blocks are fixed; any positive overlap rejects a candidate |
| Station shared power/basis | kW at explicit basis | Required for publication; current Phase 4.3 is constant over the horizon; missing/stale capacity is `UNAVAILABLE` |
| Existing sessions | fixed intervals and station-side profiles | Included in connector, vehicle, and station resources |
| Charging efficiency | fraction `(0,1]` | Required by Phase 4.2 where applicable; no generic `q=e/η` |
| Planning horizon `H` | timezone-aware instants | Required, `h_0 < h_1`, normalized to UTC for arithmetic |
| Slot size `Δ` | seconds | MVP fixed at 900 s (15 minutes), versioned |
| Tariffs, if used | currency per kWh and validity interval | Optional objective input; absent means no cost objective |
| Route energy/checkpoints | battery kWh and ordered activities | Required for route-coupled planning; Phase 3 authoritative |

Naive timestamps, malformed power, missing required capacity, incompatible
assets, and stale required data are classified before optimization as
`INVALID_INPUT` or `UNAVAILABLE` according to existing contracts. No
fallback is silently introduced. An explicitly configured curve fallback
retains its source, justification, and assumption in candidate provenance.

## 4. Candidate generation contract

For each compatible vehicle, obligation, station, connector, start slot, and
SOC state, the generator requests a fixed session from Phase 4.2. It supplies
the exact connector/station power basis, efficiency, curve, target, latest
permissible end, and availability. A candidate is retained only if the
simulator returns a usable result and the route can reach the opportunity
without an earlier Phase 3 energy deficit.

Candidates are pruned for incompatibility, unavailable or blocked windows,
insufficient dwell time, horizon overflow, missing data, connector rating,
vehicle/battery limits, individual-session limits, and simulator diagnostics.
Fixed existing station load may also eliminate a candidate before solving.
Aggregate capacity among selected candidates remains a CP-SAT constraint and
Phase 4.3 validation responsibility; candidate generation must not pre-decide
that aggregate conflict. Profiles
are station-side profiles from `ChargingPowerInterval.station_peak_power_kw`;
battery-side power is never summed as station load.

For future route-coupled sessions, candidate generation requires a state-expanded
graph internally. A state is `(vehicle, ordered route checkpoint, SOC state,
availability state)`; an arc is a simulator-backed session transition. The
generator connects arcs only when exact route simulation and SOC continuation
are valid, then emits complete per-vehicle patterns
`p ∈ P_v`. CP-SAT selects patterns, not disconnected arcs, so incompatible
SOC states, cycles, and disconnected sessions cannot be selected.

Full pruning-stage counts are a future audit requirement.
Its finite library defines the completeness boundary: a schedule is complete
only relative to the published candidate-generation policy.

The stable design identifiers are:

- scheduler result/formulation: `charging-scheduler-v1`;
- candidate-generation policy: `charging-candidate-policy-v2`;
- time and integer scaling policy: `charging-scheduler-grid-v1`;
- dependency versions retained separately: `charging-session-v1`,
  `charging-capacity-v1`, `longitudinal-energy-v1`, and every curve version.

The generator exposes these version identifiers. The future result must preserve the current
`ChargingProvenance` fields and add scheduler version, candidate policy,
snapshot fingerprint/freshness, route/energy provenance, capacity source, and
the exact simulator/validator versions; the current provenance structure is
not lossless for that future record.

The route adapter must expose, per checkpoint, arrival SOC/stored energy,
route energy to the next checkpoint, first-deficit information, minimum
required departure SOC, route provenance, and the energy model version. This
is an adapter contract for a later phase; it does not alter the Phase 3 engine.

For final capacity validation, the scheduler adapter maps
`ChargingSessionResult.start/end` to
`ProposedChargingSession.start/end`, every
`effective_power_trace.station_peak_power_kw` interval to a
`CapacityPowerInterval.power_kw`, the request power basis to
`ProposedChargingSession.power_basis`, and candidate station/connector IDs
to the Phase 4.3 snapshot. It also supplies a deterministic session ID,
vehicle ID, connector type, and charging mode from the candidate/request
record. Fixed existing sessions and reservations populate the same validator
snapshot. The result must inspect diagnostic codes rather than infer meaning
solely from the `connector_conflicts` collection name.

An already-at-target obligation is represented as a served zero-energy
obligation on a zero-duration, resource-free pattern arc; it is not a plug
event and does not consume connector or station capacity. If a future policy
requires a physical plug event, that is a different candidate with a positive
interval and must be simulated/validated normally.

## 5. Decision variables

For each complete validated pattern:

```
x_p ∈ {0,1}       1 if pattern p for vehicle v is selected
```

Exactly one pattern is selected for each vehicle with a scheduling scope:

```
sum(p in P_v) x_p = 1
```

Only a vehicle with no mandatory obligation can select an empty pattern. A pattern contains zero or more
ordered session arcs, their exact simulator outputs, and all route/SOC
transitions. A session activation `h_k` is derived by
`h_k = sum(p containing k) x_p`; it is not an independent decision.
If `P_v` is empty for a vehicle with a mandatory obligation, first
inspect the generation outcome under §9.3. Only a valid empty library
permits an infeasibility proof.

The generator retains fixed simulator facts. Selection derives event-level
power coefficients from their peak traces. Section 9 defines the proposed
objective coefficients. Current patterns forbid duplicate obligation labels
and overlapping positive sessions for one vehicle.

For each obligation:

```
y_o ∈ {0,1}       1 if obligation o is served
u_o ∈ {0,1}       1 if obligation o is explicitly unserved
```

For a pattern, `served(p,o)` is fixed by its validated transitions:
`y_o = sum(p in P_owner(o): served(p,o)=1) x_p`. Mandatory obligations require
`y_o=1` and `u_o=0`. Permitted obligations use `y_o+u_o=1`.
The upstream snapshot must provide exactly one `owner(o)`; patterns for
other vehicles have `served(p,o)=0`. Duplicate or missing ownership is
`INVALID_INPUT`, not an optimization choice.

Section 9.3 defines optional shortfall per pattern using checkpoint-specific
demand. Mandatory shortfall must be zero under the exact completion predicate.
Best-effort treatment applies only to permitted obligations.

Candidate stored energy, station energy, duration, SOC transition, and power
are not free CP-SAT variables. They are fixed simulator outputs. Station
aggregate power is a derived integer sum. Any future free energy/power
variable requires a proven exact or conservative linearization plus final
simulator validation.

## 6. Time model and integer scaling

The planning epoch is `h_0`. Selection requires UTC inputs and a positive
horizon of at most 24 hours. Convert local calendar times upstream. Preserve
datetime microseconds at event boundaries. Start slots use

```
slot(t) = floor((t − h_0) / 900 seconds)
T = {0, …, ceil((h_1 − h_0)/900 seconds) − 1}
```

The scheduling grid is 15 minutes (`Δ=900 s`) in policy version
`charging-scheduler-grid-v1`. A later resolution is a new model version. All
intervals remain half-open `[start,end)`.

Starts are generated on the slot grid. Exact simulator end times may fall
inside a slot. A candidate occupies slot `t` exactly when its exact interval
intersects that slot:

```
occ(k,t) = 1 iff [h_0+tΔ,h_0+(t+1)Δ) ∩ [start(k),end(k)) ≠ ∅
```

This outward occupancy can over-reserve capacity. It is safe, explicit, and
checked again with exact timestamps. Exact adjacent intervals have no positive
overlap, although conservative slot occupancy may prevent both sharing one
slot.

Power is scaled to integer watts:

```
p(k,t)       = ceil(1000 × max station-side power of k in slot t) W
P_limit(s,t) = floor(1000 × declared station limit at slot t) W
```

If a physical profile changes inside a slot, use its maximum over the slot or
split the candidate at the event boundary; never use an average. Existing
station-session power uses the same upper-bound rule. For a selected pattern,
`power(p,s,t)` is the fixed sum of its session-arc coefficients at station
`s`; it is not a new decision variable.

Energy is scaled to integer Wh:

```
candidate_credit(k) = floor(1000 × E_bat(k)) Wh
required_credit(o)  = ceil(1000 × required_battery_energy(o)) Wh
```

Required energy rounds upward, credited energy downward, available power
downward, and occupancy outward. Exact simulator values remain available for
final validation. Scaled bounds are checked before model construction and must
remain within CP-SAT signed 64-bit limits; overflow is rejected.
For the one-day MVP, `h_1-h_0 <= 86,400 s` and `|T| <= 96`; timestamp
offsets therefore fit in 86,400,000,000 integer microseconds. Every scaled power,
energy, objective coefficient, and accumulated sum must be within
`[-2^62,2^62-1]` before CP-SAT construction, leaving headroom for sums.

## 7. Hard constraints

These constraints are structural in the normal model and are never traded
against an objective.

### 7.1 Candidate validity and obligation selection

Require snapshot, compatibility and simulator validation for all patterns.
Require reachability evidence for route-coupled scope. Unresolved charging-only
patterns confer no route guarantee. For each obligation:

```
sum(p in P_owner(o): served(p,o)=1) x_p = y_o
y_o + u_o = 1
```

For a multi-session obligation, the state graph or selected pattern must prove
the complete ordered transition; independent sessions cannot be counted as a
completed obligation.

### 7.2 Vehicle and connector non-overlap

Every pattern is generated with internal vehicle/activity non-overlap. For
every connector and slot:

```
sum(p in P: occ(p,c,t)=1) x_p
    + fixed_connector_occupancy(c,t) <= 1
```

Vehicle overlap with travel, service, existing charging, or another session is
therefore rejected during pattern generation, while connector overlap across
selected patterns is enforced here.

The original slot occupancy above is a conservative screening option.
The implemented selector checks exact pairwise half-open conflicts with
fixed candidate times and uses event boundaries for power. The future publication gate must check exact pattern
intervals after solving by constructing ProposedChargingSession
records and passing them to the Phase 4.3 validator. Exact half-open
validation is authoritative if it disagrees with a screening approximation.

### 7.3 Availability, reservations, and horizon

Candidate generation requires:

```
[start(k), end(k)) subset vehicle availability
[start(k), end(k)) subset station operating window
[start(k), end(k)) subset connector availability
[start(k), end(k)) intersect maintenance/reservation = empty
h_0 <= start(k) < end(k) <= h_1
```

Existing reservations and sessions are fixed occupants in connector, vehicle,
and station-resource constraints. A candidate partly outside the horizon is
rejected, not silently clipped.

### 7.4 Connector and station power

Candidate simulation has already enforced vehicle, battery, connector, and
single-session station limits at the declared power boundary. Aggregate
station capacity is:

```
sum(p in P: power(p,s,t)>0) power(p,s,t) x_p + fixed_existing_power(s,t)
    <= P_limit(s,t)                         for every s,t
```

p(k,t) is station/grid-side power from the simulator, not battery-side power
and not connector rating. A missing, stale, or basis-inconsistent station
capacity makes the snapshot unavailable/invalid and prevents publication.
The current Phase 4.3 contract exposes one constant station maximum over its
operating window. A time-varying station limit requires a versioned snapshot
extension containing contiguous, timezone-aware capacity intervals; until that
extension is accepted by the adapter and validator boundary, such input is
rejected as unavailable/invalid rather than approximated. After that extension,
the capacity profile is split at every capacity event boundary; if a slot
projection is still needed, P_limit(s,t) is the floor-rounded minimum declared
capacity over the slot, never an average or a maximum.

### 7.5 Energy, SOC, and route feasibility

Selected candidates must form a chronological state path:

```
SOC_after_charge(k) = simulator final SOC(k)
SOC_before_next = route_simulation(SOC_after_charge(k), next route leg)
SOC_before_next >= reserve SOC at every route checkpoint
```

Section 6's outward Wh rounding applies to conservative projections.
The v2 mandatory predicate and §9.3 completion credit take precedence.
Requiring floored delivery to exceed or equal rounded-up demand could reject
a fully delivered 1.0001 kWh target (1,000 versus 1,001 Wh).

Only exact simulator results that reach the target, or explicit partial
results labelled as such, may be used. The final route/charge chain is
re-simulated from the exact initial SOC; a later charge cannot erase an earlier
Phase 3 deficit.

### 7.6 Physical limits and losses

The optimizer does not recreate these constraints. Phase 4.2 must validate:

```
P_battery(t) <= vehicle acceptance, battery curve, and converted connector/station limits
0 <= SOC(t) <= 1
stored energy + unserved energy = requested battery energy
station/grid energy = stored energy + declared charging loss
```

GRID_INPUT and BATTERY_OUTPUT remain distinct. Station energy comes from the
simulator result and trace; station_energy = stored_energy / efficiency is not
a general rule. Candidate provenance records power basis, curve version, and
simulator model version.

## 8. Soft constraints and diagnostic relaxation

Normal scheduling has no soft physical, safety, availability, connector, or
station-capacity constraints. A preference may be soft only when policy
explicitly permits it:

- preferred rather than required station or start;
- permitted delivery lateness;
- optional non-critical charging demand;
- optional cost or wear preference.

Diagnostic relaxation is a separate model and result type. It may add explicit
slacks to explain why the normal model has no complete solution, but must be
labelled DIAGNOSTIC_INFEASIBLE, list every relaxed constraint, and can never
be published as a feasible plan.

## 9. Lexicographic objective hierarchy

**Phase 4.4.2.3.1 design for a future optimization request.** The implemented
`charging-selection-v2` contract at the end of this document remains the
feasibility baseline. No objective passes run today. This section controls
objective definitions, scaling, proof and selection results. Sections 10–11
also describe later scheduler and publication requirements.

### 9.1 Scope and feasible set

Freeze one validated snapshot, its bounded candidate library, the enabled
stages and a versioned objective policy for the entire run. Use the sets
from §2 and the following refinements.

- V is the declared set of vehicles in scheduling scope. P is the disjoint
  union of their pattern sets P_v. Each pattern p owns an ordered sequence
  K(p) of simulator sessions. The only decisions are x_p ∈ {0,1}.
- O is the complete upstream obligation catalogue with one owner per ID,
  including obligations absent from every pattern. Require owner(o) ∈ V.
  Reject patterns referencing undeclared vehicles or obligations. M contains
  all mandatory sources and all explicit promotions under v2. Q = O ∖ M contains only
  explicitly permitted optional obligations. Q₁,…,Qᵣ partition Q in approved
  descending priority order. Use a single equal class when no differentiation
  is approved, and r = 0 for Q empty. No class is inferred from delivery IDs.
  Reject missing or overlapping memberships in a multiclass policy.
- For each owner pattern and obligation, c_po = 1 exactly for a validated
  COMPLETE transition satisfying the source window, target and energy under
  v2, including an explicit already-at-target arc. A permitted partial or
  omission has c_po = 0. The tuple `served_opportunity_ids` also lists partial
  arcs, so membership cannot establish c_po. Write y_o = Σ_{p∈P_owner(o)} c_po x_p.
- F is the set of patterns conflicting with a fixed booking. E contains
  pairs of patterns with conflicting vehicle or station-scoped connector
  occupancy. Test positive intersection of exact half-open intervals.
  Empty intervals consume no time, power or plug event.
- I ranges over elementary station intervals from the union of fixed and
  candidate trace boundaries. A_psI is the sum of active candidate piece
  peaks rounded up individually to W, D_sI the simultaneous fixed load
  rounded up per piece and L_s the static station limit rounded down to W.

The base feasible set X₀ is defined by these rows and all v2 validation gates.

```text
Σ_{p∈P_v} x_p = 1                       for each v ∈ V
y_o = 1                                 for each o ∈ M
x_p = 0                                 for each p ∈ F
x_p + x_q ≤ 1                           for each {p,q} ∈ E
Σ_{p∈P} A_psI x_p ≤ L_s − D_sI          for each s,I
```

Thus each vehicle follows one complete alternative, every mandatory
obligation is fully satisfied, occupied resources are exclusive and the
shared station bound holds at every event. Skipping every opportunity for
an optional-only vehicle requires a validated empty pattern. Request it
at generation time when appropriate.
Never insert it after solving. A nonempty pattern with only already-at-target
arcs also draws no power and earns completion credit. An empty P_v in a
valid scoped library makes its equality impossible. An owned mandatory ID with no eligible pattern also gives 0 = 1. Missing
required snapshot evidence or a failed generator cannot establish infeasibility.

Retain every existing input and temporal check, including unique IDs,
immutable collections, full owner and source consistency, initial SOC and
capacity consistency, provenance, UTC horizon ≤ 24 h, 900 s positive-start
grid, applicable windows, compatibility, maintenance, reservations, basis,
connector ratings, vehicle availability, exact SOC chaining, simulator
validity and validated fixed-only coexistence. Invalid fixed loads or
bookings fail before solving. Enforce required route, reserve and hard
service constraints upstream wherever in scope. V2 can carry unresolved
route evidence. A charging-only result with such evidence cannot certify
route feasibility. No cost, penalty or diagnostic slack can relax X₀.

### 9.2 Ordered components and activation

For each component use an integer linear form f(x) = Σ_p a_p x_p.
Use the following strict minimization order. Each comma denotes a separate
priority, including each class and each final bit. Omit only stages disabled
by the frozen policy or inapplicable to the entire scope. Record why.

```text
(−S₁,…,−Sᵣ, U₁,…,Uᵣ, L, C, G, W, N, B, x₁,…,xₙ)
```

All service counts precede every shortfall stage, including lower classes'
counts before higher classes' shortfalls. This preserves the original §9
order. Mandatory service is constant over X₀. A missed hard target never
enters U. Each later component may decide ties only.

| Rank | Component and unit | Activation in the proposed MVP | Trade-off resolved |
|---|---|---|---|
| 1 | Maximize S_j, complete optional obligations per class, integer count | All nonempty Q_j with §9.3 evidence | A confirmed completion can outweigh many partial kWh |
| 2 | Minimize U_j, conservative optional battery shortfall per class, Wh | Same scope as S_j, inseparable from optional scoring | Smaller residual precedes lateness or savings |
| 3 | Minimize L, total permitted delivery lateness, s | Deferred pending fixed route completion data and soft policy | Preferred deadlines precede cost |
| 4 | Minimize C, total electricity charge, millionths of one currency | Deferred pending tariff and metering inputs | A cheaper profile can consume more grid energy |
| 5 | Minimize G, total modeled grid input, Wh | Enabled for comparable grid energy | A later, more efficient charge can win |
| 6a | Minimize W, total start delay from opportunity opening, s | Enabled as a scheduling preference | Earlier starts can outweigh fewer sessions |
| 6b | Minimize N, positive-duration candidate sessions, integer count | Enabled | Fewer plug events precede any future wear preference |
| 7 | Minimize B, sum of approved integer stress points | Deferred pending a bounded versioned definition | Wear cannot displace service, energy or timing |
| 8 | Minimize x₁ through xₙ in ascending pattern-ID order, bits | Always last | Resolves operational ties only |

The first mandatory-only profile therefore orders G, W, N and the bits.
An optional profile adds S and U first. A profile requiring an unavailable
stage must fail preflight. Never give just one candidate a zero price,
zero shortfall or zero delay because its data is missing. A disabled
component has no value. All fixed bookings are constants across X₀ and
excluded from scores but retained in resource constraints.

### 9.3 Service and shortfall

```text
S_j(x) = Σ_{o∈Q_j} y_o
U_j(x) = Σ_{o∈Q_j} Σ_{p∈P_owner(o)} u_po x_p
```

For each optional (p,o) on the owning vehicle, validate a unique checkpoint
record. Let z_o be the maximum of its target and minimum SOC (absent minimum
means zero). Compute R_po = B_v × max(0, z_o − arrival_SOC_po) in stored kWh
using the same exact decimal-ratio rule in §9.5 for executed and skipped
records. Require pre-charge SOC in [0,1] along this pattern's actual state
path. Reconcile executed demand with simulator requested kWh within 1e-9.
Do not independently round a floating request or borrow state from another
pattern. For example, 50 × (0.4 − 0.3) gives exactly 5,000 Wh by this rule.
Let H_po be simulator battery kWh credited to this obligation only, zero
on omission. Do not credit later charges to earlier checkpoints.

```text
u_po = 0                                                     if c_po = 1
u_po = max(0, ceil(1000 R_po) − floor(1000 H_po))             otherwise
```

For incomplete records require 0 ≤ H_po ≤ R_po and reconcile partial
energy with the simulator. Reject inconsistent projections before optimization.
A skipped zero-demand checkpoint has zero
shortfall but no completion credit without its explicit zero-duration arc.
A complete fractional-Wh delivery gets zero shortfall under the exact v2
predicate. The separate outward roundings on incomplete records can add
less than 2 Wh per record relative to the exact deficit. Report raw kWh
separately. U measures summed checkpoint shortfalls. Repeated SOC targets
can expose the same deficit at multiple checkpoints, so U is unsuitable
as a unique physical energy total. Outward rounding can reverse close raw
rankings. A requirement and credit of 10.1 and 9.9 Wh score 2 Wh, while
10 and 9 Wh score 1 Wh. The integer criterion explicitly prefers the latter.

The current selector has no complete optional catalogue or skipped-state
records. Pattern totals omit skips. Every optimization request needs
a frozen list of scoped vehicles, capacities, initial SOC and owned source
opportunities. For optional scoring additionally require one
validated state record per omitted optional (pattern ID, opportunity ID).
A skipped-state record needs chronology and provenance, including earlier
charges, fixed activity and any route transitions affecting that checkpoint.
Empty patterns have no session initial SOC. Validate their records against
the vehicle snapshot too. Reuse existing session results for executed arcs.
Bind evidence, class policy, per-vehicle generation results, counts,
diagnostics and limits to the same snapshot and library fingerprint.
Reject undeclared IDs, inconsistent owners, missing records or attempts to
demote hard service. Reject any optimization request with Q nonempty
and S or U disabled. Until skipped-state evidence exists, restrict the first
optimization profile to mandatory-only requests. Optional libraries can still
use the separately requested v2 feasibility path. Never silently optimize
them for low consumption alone.

Inspect generation diagnostics before interpreting an empty or truncated
library. A generator or simulator fault classified FAILED takes precedence
even inside GENERATED, NO_CANDIDATES or LIMIT_REACHED. Return FAILED.
Reject malformed input as INVALID_INPUT and unavailable required evidence
as UNAVAILABLE. Distinguish a known unusable alternative from missing
required information. Only valid generation with documented exclusions
or deterministic bounds permits a proof over the retained library.

### 9.4 Time, cost, energy, sessions and wear

Use per-pattern coefficients below. All sums over k refer to K(p).
Define sec⁺(d) = ceil(max(0, d in integer microseconds) / 1,000,000).
Only objective durations are quantized. Exact hard windows remain unchanged.

For G and C use a single comparable grid quantity g_k per session.
A zero-duration arc has g_k = 0 and needs no tariff. For GRID_INPUT
use simulator grid kWh. All energy inputs must be nonnegative. For BATTERY_OUTPUT the current grid field equals
station output under unit efficiency. Use it only under an explicit
synthetic lossless upstream assumption shared across the comparison.
Otherwise require a validated upstream conversion with provenance
supplying g_k for both objectives, or reject the grid profile. Do not
compare a battery-only value directly to measured grid input.

- **L**. For each fixed, uniquely assigned soft delivery d of this vehicle,
  require the pattern-specific service completion t_pd and preferred deadline
  τ_d in UTC. Set L_p = Σ_d sec⁺(t_pd − τ_d). Include each delivery once.
  A hard deadline remains a feasibility test. No early-service bonus.
  Charging end cannot substitute for delivery completion. Missing route
  evidence or policy prevents activation.
- **C**. In a future approved tariff profile, partition every billed session
  into disjoint half-open pricing periods b with nonnegative decimal rates
  r_b in a single currency/kWh. Require complete coverage, one rate per
  instant, version, validity and energy e_kb in grid kWh integrated to the
  pricing boundaries. Require Σ_b e_kb = g_k in the declared decimal
  energy representation.
  C_p = roundEven(10⁶ × Σ_{k,b} r_b e_kb). Multiply before rounding, once
  per pattern. A taper piece crossing a rate change needs authoritative
  subinterval energy. Neither constant peak nor proportional splitting
  of the piece average proves that energy. Reject gaps, overlaps, unsupported
  negative prices, mixed currencies and missing splits if requested.
- **G**. G_p = roundEven(1000 × Σ_k g_k). The former
  “grid energy/loss” stage means grid input only. Report modeled charging
  loss separately. When stored demand differs, minimizing loss and grid
  input can rank patterns differently. No extra loss priority is approved.
- **W**. W_p = Σ_{k with a_k < b_k} sec⁺(a_k − opening(o(k))).
  Use the retained source's UTC window start as the declared release
  reference. Reject missing windows or negative offsets. This measures
  start deferral, including any unavoidable delay. Queue time and actual
  vehicle waiting would require separate arrival and readiness evidence.
- **N**. N_p = Σ_k 1[a_k < b_k], matching `session_count`. Include permitted
  positive partials. Empty patterns, omissions and zero-duration arcs
  contribute zero to W and N. Require complete interval metadata.
- **B**. B_p would be a supplied nonnegative bounded integer score per
  pattern under one approved model, scale, provenance and declared maximum.
  No numerical wear model, conversion from power or SOH data is approved.
  Reject a request to enable this stage until a separate versioned decision.

Disabled future stages require no fabricated inputs. Missing required facts
block the requested profile, with an explicit unavailable-data diagnostic.
Malformed or contradictory facts are INVALID_INPUT. Neither case permits
automatic substitution of another profile.

### 9.5 Exact arithmetic and preflight

Use the existing station scaling rule from the v2 section. For objective
inputs parse finite canonical decimal strings as exact integer ratios, using
the shortest round-trip decimal representation of retained simulator
numbers. Preserve tariff decimals without a binary float conversion.
For this proposed policy cap decimal text at 64 ASCII characters,
34 significant digits, a signed exponent of magnitude ≤ 400 and at most
400 decimal places after expansion. Check before expanding powers of ten.
Reject malformed, non-finite, Boolean and out-of-policy values.
Use arbitrary-precision integers for intermediate products, sums, quotient
and remainder. roundEven means nearest integer with half ties to even.
Reject invalid signs and missing measurements before rounding. Keep
raw inputs and scaled integers. For G and C quantization error is at
most half a unit per selected pattern, |V|/2 units per selection and |V|
units in a pairwise difference. Exact lexicographic comparisons
refer to these integers. Per-pattern rounding can tie close values or
reverse the order of close fleet totals. Keep unrounded totals for audit.

Let M₆₂ = 2⁶² − 1. Preflight every solver coefficient, sign conversion,
domain endpoint, accumulated load, RHS and locked value within ±M₆₂.
Check expression activity over **all** Boolean alternatives before using
exclusivity. For a row Σ a_p x_p, its unrestricted interval is
[Σ min(0,a_p), Σ max(0,a_p)]. Include offsets and both extrema after
normalizing bounds. Retain v2's stronger check for fixed load plus all
candidate loads. Encode each lock as the same integer expression with
equal lower and upper bounds. Validate the full model after each change.

For each objective independently, require Σ_p |a_p| ≤ 2⁵³ − 1 as a
conservative exact-integer reporting limit within M₆₂. This covers all
candidate coefficients, including negated counts, and leaves room for a
lock's RHS. For conservative energy projections, also bound required and
credited Wh separately by M₆₂ before subtraction, even if the difference
is small. Never derive a lock from a floating objective or best bound.
Tighter feasible bounds for nonnegative stages are Σ_v max_{p∈P_v} a_p
when all P_v are nonempty. Specifically S_j ≤ |Q_j|, N ≤ total selected
arcs, W ≤ 86,400 N when releases lie in the horizon. For earlier releases
use actual deltas. U, G, tariff, lateness and any approved score use their
computed full coefficient bounds. Check each canonical bit as a unit row.
On unsafe arithmetic return INVALID_INPUT with the failing component and
bound before solving. No clipping, reduced resolution or giant weights.

### 9.6 Sequential solves and proof

Index the enabled minimized scalar functions, including individual tie bits,
by i = 1,…,m. Use one shared monotonic time budget for validation, model
construction, solves and canonicalization. Retain v2's finite positive limit
(default 30 s) as a total budget. Pass only remaining time to each solve.
Check the deadline before starting each pass. Do not assume a wall-time
limit gives identical stopping points or hard real-time interruption.

1. Establish a validated witness for X₀ with a feasibility solve. This
   covers an empty objective list and separates infeasibility from timeout.
2. With all prior equalities retained, replace the previous objective by
   f_i alone. Request exact integer optimization with both absolute and
   relative gap limits explicitly zero. Disable early success on first
   solution for objective passes.
3. On exact OPTIMAL, validate the complete Boolean vector against X₀ and
   all locks. Recompute z_i = f_i(x) from its integers. Save that witness,
   add f_i(x) = z_i and continue. Never infer proof from rounded bound
   equality. Stop on any unproved stage under §9.7.
4. A pass can be elided only with an exact proof over the current
   nonempty feasible set. An identically zero coefficient row is one
   example. A validated prefix witness with the next bit already
   zero proves that bit optimal by its Boolean lower bound. Lock it directly.
   A witness with bit one provides no such proof. Record each proof and value.

Formally z_i = min_{x∈X_{i−1}} f_i(x) and
X_i = {x ∈ X_{i−1} | f_i(x) = z_i}. A proven minimizer witnesses that X_i
is nonempty. By induction X_i contains exactly the feasible vectors with
the best prefix of length i. A later choice cannot worsen an earlier
component. With no proof the equality could remove the true minimizer,
which is why an incumbent alone never advances the objective sequence.

OR-Tools can report success for a pure feasibility solve or a configured
gap limit. Its objective and bound response fields use doubles. See the
[CP-SAT response contract](https://github.com/google/or-tools/blob/v9.15/ortools/sat/cp_model.proto#L634-L685)
and [gap parameter semantics](https://github.com/google/or-tools/blob/v9.15/ortools/sat/sat_parameters.proto#L319-L338).

### 9.7 Stopping, status and audit contract

A witness is a fully assigned vector for this exact frozen model that passes
all hard rows, eligibility checks and proved locks on independent exact
recomputation. Retain the previous validated vector before starting a pass.
The following rules separate a pass status from the overall selection.

| Observation | Required behavior |
|---|---|
| Base OPTIMAL or FEASIBLE with valid witness | Existence is established. Start objectives if time remains. No objective proof yet. |
| Exact objective OPTIMAL | Validate and lock only that component. Final OPTIMAL requires the whole enabled sequence including canonicalization. |
| Objective FEASIBLE | Stop. Keep the better of the previous and new valid witnesses on this component, retaining the previous on equality. Report FEASIBLE with the proved prefix only. |
| UNKNOWN or exhausted budget | Never read new solution values from UNKNOWN. Retain the saved witness as overall FEASIBLE, or return UNKNOWN without one. No new proof. |
| Base INFEASIBLE | No feasible selection in this library. No witness. A bounded library cannot prove operational impossibility. |
| INFEASIBLE on any objective pass, including the first | An invariant failed. Return FAILED and investigate the model, locks and extraction. Never declare the original problem infeasible. |
| MODEL_INVALID, unavailable solver, exception or invalid witness | Stop with MODEL_INVALID, SOLVER_UNAVAILABLE or FAILED as applicable. No selected output. Preserve earlier evidence for diagnostics only. |
| Invalid configuration, arithmetic or contradictory request | INVALID_INPUT before solving. No witness. |
| Missing required evidence | UNAVAILABLE before solving. No witness. This is separate from an unavailable solver import. |
| Deliberate cancellation | CANCELLED. Stop and retain prior evidence for diagnostics only. No selected output. |

Reject any purported optimum worse than an already validated witness at that
stage. A missing witness on a success status is a failure. A timeout may
leave all operational stages proved while some canonical bits remain
unfixed. Record that distinction. An incumbent can still be partial
with respect to optional demand. No selection status authorizes publication.

The proposed versioned optimization result adds UNAVAILABLE and CANCELLED
outside v2. It must separate overall status, termination reason,
incumbent presence and source pass, selected IDs, fulfilled/partial/skipped
obligation IDs, proved operational prefix, canonical prefix length and
canonical completion. Only OPTIMAL and FEASIBLE expose selected output.
For that output compute the entire enabled integer vector, marking every
unproved suffix value as evaluated only. An empty selection for an empty
scope is a valid witness and must be distinguishable from no incumbent. Report optional coverage as complete
iff every optional y_o = 1, including vacuous completion when Q is empty.
If any optional ID is partial or omitted, report incomplete coverage even
if the optimum is proven. Keep run lifecycle independent of both fields.

Record each pass's identity, direction, units, scale,
coefficient fingerprint, raw status or skip reason, exact incumbent value,
diagnostic bound with direction, exact lock if proved, elapsed and remaining
time. Use minimization signs for locks and bounds. Expose served counts
as positive counts with the sign transformation recorded. Distinguish absent
values from zero. Record snapshot/library fingerprints,
generation policy, truncation flags and counts, model, objective and solver
versions, parameter set and diagnostics. Keep v2 scalar feasibility defaults
out of the proof record. Future publication completion in §10 is separate.

### 9.8 Canonical order and complexity

Sort unique pattern IDs by ascending case-sensitive UTF-8 bytes, with
no locale or input-order dependence. Reject duplicate or invalid IDs.
Let p₁,…,pₙ be this order and x_i = x_{p_i}. Build variables, resource
rows, events, ownership rows and coefficient lists in stable key order.
Use the pinned solver, one worker, explicit seed (default 0), fixed
parameters and identical model construction. Apply §9.6 to each bit
with 0 preferred to 1. A prefix lock excludes all vectors with a larger
first differing bit. Two distinct final selections must differ in at least
one bit, so completing all locks determines one unique vector. In a
one-of-two tie the later ID wins. This is intentionally different from
preferring the earliest selected ID.

A completed proof on the identical integer model determines the same
selected IDs regardless of search order. Seeds alone cannot guarantee this.
Runtime, search path, partial incumbents, diagnostics and timeouts may
differ across runs and environments. Changing solver versions, generated
IDs, scales or the library requires a new recorded run.

For n patterns and d enabled operational components the direct procedure
needs at most 1 + d + n solves. With 20 vehicles and 64 retained patterns
each in a single library per vehicle, n can reach 1,280. Repeated passes
can exhaust the budget. No runtime guarantee follows from this design.
See §12 for model size. Optimality means optimal for the frozen generated
library, integer resolution, enabled profile and conservative envelopes.
It cannot establish a global optimum over continuous times, alternate
routes, omitted patterns or actual charger behavior.

## 10. Result and infeasibility semantics

These are future scheduler-result classifications, not replacements for the
existing ChargingStatus or CapacityStatus. A scheduler result retains the
underlying simulator and Phase 4.3 diagnostics. Its primary completion and
optimality dimensions are:

```
completion ∈ {COMPLETE, PARTIAL, NONE}
optimality ∈ {OPTIMAL, NON_OPTIMAL, NOT_EVALUATED}
```

| Condition | Classification |
|---|---|
| malformed snapshot, units, timestamps, or IDs | INVALID_INPUT |
| required asset, curve, capacity, or reservation data missing/stale | UNAVAILABLE |
| valid model proves that no plan satisfies every hard requirement within scope | INFEASIBLE |
| valid selection misses any permitted obligation | PARTIAL |
| all scoped obligations served and final validation passes | COMPLETE_FEASIBLE |
| complete feasible incumbent before optimality at time limit | COMPLETE_FEASIBLE_NON_OPTIMAL |
| partial feasible incumbent before optimality at time limit | PARTIAL_FEASIBLE_NON_OPTIMAL |
| partial feasible incumbent after a completed best-effort solve | PARTIAL_FEASIBLE |
| timeout without incumbent and without proof | UNKNOWN |
| solver/runtime failure | FAILED |
| deliberate cancellation | CANCELLED |

An infeasibility result includes unsatisfied obligation IDs, candidate rejection
reasons, bottleneck connector/station intervals, and whether infeasibility was
proven. A timeout without an incumbent is not infeasibility. A partial result
never claims a complete target or delivery plan.

Only a proof that no hard-feasible selection exists permits INFEASIBLE.
Optional misses alone mean partial coverage, even when optimal within the
library. A timeout with an incumbent reports
both completion and optimality dimensions; it is never relabelled as proven
infeasible.

## 11. Determinism and reproducibility

Sort vehicles, obligations, stations, connectors, candidates, slots,
reservations, and diagnostics by stable canonical keys before model creation.
Candidate IDs are deterministic from identity, time, SOC state, and model
versions.

Record scheduler, simulator, curve, and capacity-validator versions; snapshot
ID and provenance; slot/epoch/scales; CP-SAT and OR-Tools versions; fixed
random seed; parameters; num_search_workers=1; solver status; objective
values; best bound; wall time; incumbent presence; candidate counts; and final
validation diagnostics.

CP-SAT does not guarantee identical results across versions, machines, or
parallel settings. Same-version, same-parameter, single-worker runs over the
same canonical snapshot are the MVP reproducibility target.

## 12. Complexity and implementation limits

With n = |P| patterns, at most k sessions per pattern, e elementary
station intervals summed over stations and d active operational stages,
there are n binary decisions. Direct pairwise conflict checks take
O(n² k²) time, plus O(n k f) comparisons against f fixed bookings and
O(f²) fixed-pair checks. Capacity rows have at most O(n e) nonzeros.
Operational equalities need O(d n) coefficients and bit locks O(n).
Candidate generation and search can dominate these costs. Even a single
solve can require combinatorial search. The §9.8 bound counts calls only.

The one-day MVP bounds entities, horizon, slot size, candidate starts, SOC
states, and route checkpoints. If bounds are exceeded, return an explicit
bounded-model failure/UNKNOWN or use a documented deterministic pruning policy.
Never silently omit obligations.

## 13. Adversarial scenario contract

| Scenario | Expected behavior | Required evidence |
|---|---|---|
| Two vehicles, one connector | connector NoOverlap; one may be partial/unserved | connector resource test |
| Multiple connectors, one station cap | station-side upper-envelope sum rejects excess | shared-capacity test |
| Incompatible vehicle/connector | candidate rejected as infeasible | compatibility diagnostic |
| Vehicle unavailable/station closed | candidate unavailable, not clipped | window tests |
| Maintenance/reservation overlap | fixed block rejects positive overlap | block adjacency tests |
| Existing vehicle session | vehicle non-overlap rejects candidate | fixed activity test |
| Target reached early | exact simulator end retained | target-boundary test |
| High-SOC taper | candidate duration/energy includes curve | curve test |
| Changing station capacity | reject under current constant-limit contract; enforce each interval after a versioned capacity-profile extension | capacity-profile test |
| Connector below vehicle acceptance | simulator connector limit governs | limiting-factor test |
| Deadline cannot be met | proven hard failure is INFEASIBLE within scope, permitted misses are reported separately | deadline explanation |
| Partial charge only | unserved energy is explicit | partial-result test |
| No compatible connector | no candidate with typed reason | empty-candidate test |
| Window outside horizon | reject; do not clip | horizon test |
| Naive/mixed timezone | invalid before solve | timestamp test |
| Exact session adjacency | exact Phase 4.3 validation permits sharing; conservative slot screening may reject the pair as safe pruning, not physical infeasibility | adjacency test |
| Feasible non-optimal timeout | incumbent and non-optimal metadata | timeout test |
| Route deficit before station | reject; later charge cannot erase it | route re-simulation test |
| Simulator rejects approximation | final validation rejects publication | post-validation test |

## 14. Known limitations and unresolved decisions

- CP-SAT feasibility and candidate generation are implemented. Scheduling
  objectives, publication validation, persistence, APIs and UI remain pending.
- A finite candidate library can miss a feasible schedule between candidate
  starts; completeness is relative to the published generation policy.
- Conservative slot envelopes can over-reserve capacity and occupancy.
- SOC state expansion needs an approved bound for SOC buckets and checkpoints.
- Tariff, wear, demand-charge, thermal, and degradation inputs are optional and
  must not be invented.
- A station without declared shared capacity is unavailable for publication.
- No telemetry, manufacturer benchmark, or real-world accuracy claim is made.

## Phase 4.4.2.1 candidate-pattern implementation contract

The first implementation slice is the bounded candidate library, implemented
in `backend/app/charging/candidates.py`. It does not select a schedule and it
does not create CP-SAT variables. Its immutable contracts are
`CandidateGenerationRequest`, `ChargingCandidateSession`,
`ChargingCandidatePattern`, `CandidateGenerationResult`,
`CandidateDiagnostic`, `CandidateProvenance`, and `RouteFeasibilityEvidence`.

The generator calls the Phase 4.2 simulator for every retained start,
connector, and SOC state. It never reconstructs charging power, losses,
tapering, or SOC transitions from a rate approximation. A positive-duration
candidate carries the simulator's contiguous power trace and reconciles
requested, stored, unserved, and station-side energy. A zero-energy target is
zero-duration and resource-free. Partial results are retained only when the
opportunity explicitly allows them; mandatory obligations are not silently
downgraded. Missing route evidence is `UNRESOLVED` unless required by policy,
in which case generation rejects it as unavailable.

The versioned default policy is `charging-candidate-policy-v2` on the
`charging-scheduler-grid-v1` 15-minute UTC grid. Its bounds are 96 start slots,
32 accepted alternatives per opportunity, two sessions per pattern, and 64
patterns per vehicle. These are policy limits, not completeness claims. Hitting
one returns `LIMIT_REACHED` metadata and a structured
`CANDIDATE_POLICY_LIMIT` diagnostic. Candidate IDs and deduplication keys are
canonical SHA-256-derived values over vehicle/opportunity/resource/time/SOC,
profile, and policy fields; they do not depend on object identity or unordered
iteration.

Each generated session is mapped to a Phase 4.3 proposed session using the
simulator's station-side trace and checked against the immutable
availability/capacity snapshot and fixed existing sessions. Conflicts between
different candidate alternatives are checked by the selector. A generated candidate is individually valid, not proof that all
generated candidates can coexist. Publication still requires exact simulator
validation, Phase 4.3 validation, and Phase 3 route re-simulation.

## Phase 4.4.2.2-C CP-SAT selection implementation contract

The versioned optimization request/result, proof records, candidate-library
scope, energy evidence, delay policy and lifecycle representation are specified
in [CHARGING_OPTIMIZATION_CONTRACT.md](CHARGING_OPTIMIZATION_CONTRACT.md).
That document does not alter the mathematical decisions below or implement
the objective optimizer.
The implementation-readiness audit in
[CHARGING_MVP_EVIDENCE_AUDIT.md](CHARGING_MVP_EVIDENCE_AUDIT.md) finds the
current candidate `grid_energy_kwh` field insufficient to prove a common
grid-input boundary for every power basis; a G-enabled request must reject
missing or incompatible boundary evidence.
The session-level boundary and directed conversion evidence contract is
specified in [CHARGING_GRID_ENERGY_EVIDENCE.md](CHARGING_GRID_ENERGY_EVIDENCE.md).

The current `charging-selection-v2` model selects complete patterns with
one Boolean x[p] per pattern and exactly one selected pattern per represented
vehicle. The objective is feasibility only. A proof applies to this bounded
library and these conservative envelopes. The optimizer cannot establish
feasibility for routes outside the library.

### Hard obligations

The originating immutable ChargingOpportunity supplies the ID, window, target,
minimum SOC and partial policy. A generated session retains that opportunity.
All references to an ID must agree on the source and vehicle. Battery capacity, initial SOC before the first session and snapshot IDs
must agree across alternatives for each vehicle. Later sessions use chained SOC. Owners for explicitly requested mandatory IDs
must be supplied exactly once via obligation_owners. Conflicting or missing
declarations are INVALID_INPUT. The hard set is the union of explicit IDs
and mandatory opportunities retained in the library, whose owner is the
generating vehicle. Always supply the full upstream mandatory list, including
IDs with no candidate. An absent owned ID makes the model INFEASIBLE.

For each hard ID o, sum x[p] over eligible patterns equals 1. A unique session
for the correct vehicle must meet the source window and effective target
z = max(target_soc, minimum_soc_after_session or 0). Required stored kWh
equals usable_capacity_kwh × (z − initial_soc) for that transition. A valid,
available, feasible COMPLETE result must agree in both status and completion,
reach z within 1e-12 SOC, reconcile required, requested and stored kWh within
1e-9 kWh and have at most 1e-9 kWh residual. This is a validation predicate on
exact simulator data. No free energy variable or rounded Wh comparison is
used for this predicate. Section 7.5's Wh screen concerns future integer
energy projections. Optional PARTIAL arcs may appear only under explicit
permission. Even when an optional ID becomes mandatory at selection, a partial
arc contributes zero coverage. Contradictory evidence is INVALID_INPUT.

### Resource validation and scaling

The time contract is aware timestamps with UTC offset zero and a positive
horizon of at most 24 hours. Positive candidate starts lie on the 900-second
grid from the epoch. Fixed bookings need positive durations, station-scoped
fixed_connectors evidence, a compatible available connector and exactly one
constant or contiguous profile. The same connector evidence also constrains
any positive candidate on that resource. Reused profiles, traces and windows
must be immutable tuples to prevent loss of load on a second read. Station windows must cover the static
horizon. Invalid snapshots, including fixed-only capacity or occupancy
conflicts, return INVALID_INPUT before solver construction. Vehicles are
global, connectors are keyed by (station, connector), and an overlap requires
max(starts) < min(ends). A zero-duration target consumes no resource.

The selector refines the section 6 slot inequality at every trace or fixed
power event. Identical coefficients across a slot boundary need one row.
For every elementary half-open interval I and station s, enforce

```
sum_p x[p] × sum_active_pieces(p,s,I) ceil(1000 × station_peak_power_kw)
  ≤ floor(1000 × station_limit_kw) − sum_active_fixed(s,I) ceil(1000 × power_kw).
```

Fixed profile values are declared constant on each piece. Simulator averages
remain energy data only. The simulator peak bounds the full piece, including
a taper. A missing or invalid peak fails closed. The Phase 4.3 generation
adapter uses the same peaks. Grid starts are unchanged. Event refinement
allows adjacency within a slot and can still conservatively reject tapering
pairs. Decimal kW representations are scaled using integer ratios. Bound each
power, fixed load, pattern coefficient, total including all alternatives,
available capacity and pattern count by 2^62 − 1 before CP-SAT. Unit Boolean
sums are bounded by the pattern count. No clipping or signed wrap is allowed.

Pattern IDs are SHA-256-derived from vehicle, planning horizon, snapshot IDs,
policy/grid versions, sorted opportunities, route status and ordered session
identities and signatures including peaks. Empty patterns retain vehicle and
scope. Regenerate v1 libraries before using selection v2.

### Solver boundary

OR-Tools is a required runtime dependency. Use one worker, a nonnegative
signed 32-bit seed (default 0), positive finite seconds (default 30), and
Boolean logging. The public statuses are OPTIMAL, FEASIBLE, INFEASIBLE,
MODEL_INVALID, UNKNOWN, FAILED, INVALID_INPUT and SOLVER_UNAVAILABLE.
Only OPTIMAL and FEASIBLE carry incumbents. FAILED covers runtime errors.
SOLVER_UNAVAILABLE covers an unavailable solver import. Wall times can differ.
Phase 4.4.2.3 covers objectives and deterministic optimization only. Exact
charging re-simulation, Phase 4.3 plan validation, Phase 3 route validation
and publication remain later work.
