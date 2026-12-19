# Optimization Model

## Status

Phase 1.6 describes a future joint fleet optimizer. Charging-only feasibility
selection is implemented through Phase 4.4.2.2-C. Phase 4.4.2.3.1 specifies
the objective hierarchy. Optimization and publication checks remain pending.

## Relationship to Phase 4.4.1

This document is a broader, future fleet-assignment architecture. Its joint
assignment sketch, illustrative distance-based energy equation, weighted
objective example, and 5-or-15-minute charging sketch are not the authoritative
charging scheduler contract. For the charging-only MVP with fixed upstream
assignments, use CHARGING_SCHEDULING_FORMULATION.md: simulator-backed
per-vehicle patterns, 15-minute versioned slots, sequential lexicographic
optimization, and mandatory Phase 3/4.2/4.3 validation gates. A future joint
optimizer may reconcile this document through a separate formulation review.

## Charging selection design for Phase 4.4.2.3.1

[Section 9 of the charging formulation](CHARGING_SCHEDULING_FORMULATION.md#9-lexicographic-objective-hierarchy)
is authoritative. The design stays inside the charging domain. No persistence,
API, worker or route decisions are introduced.

1. **Freeze the inputs.** A versioned optimization request would reuse the
   v2 feasibility request and add a complete owned scope, per-vehicle state,
   generation outcomes, policy, fingerprints and required scoring evidence.
   Check generation diagnostics and validate every candidate against that
   scope. A missing optional record cannot become zero demand.
2. **Build one hard model.** Preserve v2 mandatory completion and all resource
   checks. Derive checked integer coefficients from immutable pattern facts.
   Get a feasibility witness before comparing alternatives.
3. **Prove the priorities in order.** For the first mandatory-only profile,
   minimize comparable grid Wh, opening-relative delay seconds and positive
   session count. Optional scope requires the complete scoring extension.
   Prepend all complete-service counts by class, then all conservative
   shortfalls by class. Soft delivery lateness and tariff cost have reserved
   positions before grid energy. Wear follows session count only after a
   validated model exists. No stage can relax an earlier result.
4. **Resolve ties.** Minimize the pattern-selection bits individually in
   ascending ID order. Lock each proved value. Use one shared budget and
   preserve the last validated witness on an inconclusive search.
5. **Return an auditable selection.** A separate typed result would record
   the exact score vector, component proofs, coverage, tie-break progress,
   solver outcome, elapsed budget and library scope. Overall OPTIMAL requires
   every enabled stage and canonical bit to be proved. FEASIBLE carries no
   such guarantee. Neither outcome establishes publication readiness.

The [design review](CHARGING_OBJECTIVE_REVIEW.md) records numerical examples,
contract gaps and review decisions. The remaining sections concern a future
joint fleet model. Their assignment variables, repairs and illustrative
weighted score are outside charging selection.

## Recommended computational design

Use a staged pipeline with a coupled assignment/charging feasibility core:

```text
Validate and snapshot inputs
→ Generate bounded route candidates
→ Build feasibility graph
→ CP-SAT assignment + time/energy/charger constraints
→ Route refinement
→ Charging schedule refinement
→ Bounded repair/local improvement
→ Metrics, explanations, and versioned plan
```

A delivery may be assigned only if at least one route and charging option can satisfy timing, battery reserve, station reachability, connector compatibility, and capacity. A purely greedy assignment followed by charging is unsafe because locally feasible assignments can consume scarce charger windows.

## Stage A — Vehicle assignment

Inputs: vehicle availability, depot, payload, battery/SOC, reserve, consumption, delivery load/location/window/priority, route candidates, charging candidates.

Decision variables:

- `y[v,d,r] ∈ {0,1}`: vehicle `v` serves delivery `d` using route candidate `r`.
- `u[d] ∈ {0,1}`: delivery `d` is explicitly unassigned.
- `L[d] ≥ 0`: lateness, only in diagnostic/soft-lateness mode.

Constraint:

```text
Σ(v,r) y[v,d,r] + u[d] = 1
```

Also enforce payload, availability, time windows, route continuity, battery feasibility, and charger resource feasibility. Outputs include assignment, timing, energy, charging needs, slacks, and rejected-candidate reasons.

Complexity is NP-hard; candidate pruning reduces the practical model size from the naive `V^D` space to the remaining candidate arcs. Failure conditions become explicit unassigned reasons.

## Stage B — Route optimization

Inputs: origin, delivery sequence, route candidates, distance, duration, geometry, vehicle energy parameters.

Outputs: selected route, ordered stops, distance, duration, energy, alternatives, and explanation. Use an external adapter, deterministic fixtures, or a local distance model. For multiple stops, use OR-Tools Routing or bounded insertion/local search with time limits. Do not claim global optimality unless proven.

## Stage C — Energy estimation

Inputs: distance, vehicle kWh/km, payload if available, optional environmental multiplier, optional auxiliary energy.

MVP equation:

```text
trip_energy_kwh = distance_km × consumption_kwh_per_km
```

Optional calibrated extension:

```text
trip_energy = distance × base_rate × environment_multiplier
              × (1 + payload_factor × payload/reference_payload)
              + auxiliary_energy
```

Every estimate stores its model version and assumptions. Unsupported adjustments are not invented.

## Stage D — SOC simulation

Let `S_i` be stored energy in kWh and `B` usable battery capacity:

```text
S_next = S_current - segment_energy + stored_charge_energy
SOC = S / B
```

At every checkpoint:

```text
B × reserve_fraction ≤ S ≤ B
```

Return SOC before/after each segment, reserve margin, charge energy, and the first infeasible checkpoint.

## Stage E — Station selection

Filter stations by reachability, operating hours, connector compatibility, power, existing reservations, and ability to complete the next route segment. Rank remaining options by detour, waiting time, charging duration, congestion, energy, and future conflict risk. Station selection must be evaluated against the whole route, not the immediate stop alone.

## Stage F — Charging schedule

For this broader future joint model, a later approved formulation may use
time-indexed variables. This is not the Phase 4.4.1 charging-only contract:
that contract fixes 15-minute slots and selects simulator-backed patterns
instead of free start, duration, and energy variables.

The discrete model can have `O(V×S×C×T)` binary variables, so cap fleet size, candidate stations, horizon, time resolution, and solver runtime.

## Stage G — Conflict and infeasibility handling

1. Reject invalid input.
2. Remove statically impossible candidates.
3. Solve with hard constraints.
4. Attempt bounded repairs: alternate vehicle, route, station, earlier charging, or resequencing.
5. If no complete plan exists, return explicit `PARTIAL` or `INFEASIBLE` output.

Never silently relax a hard constraint. A separate diagnostic-relaxation mode may use high-penalty slack variables, but it must never be published as feasible.

## Historical weighted objective for joint assignment

Let `L` be lateness, `E` energy, `D` distance, `W` charging wait, `N` charging sessions, `B_w` a labeled battery-wear proxy, and `U` unassigned deliveries:

```text
minimize Z = wL·L_norm + wE·E_norm + wD·D_norm
           + wW·W_norm + wN·N_norm + wB·Bw_norm + wU·U_norm
```

This historical score illustrates a trade-off. Normalization alone gives
no strict priority guarantee. Hard violations disqualify a schedule before
scoring. The charging selector uses the sequential formulation above.

## Numerical example

Battery `60 kWh`, initial SOC `80%`, reserve `20%`, efficiency `0.20 kWh/km`:

- Available energy above reserve = `60 × (0.80 − 0.20) = 36 kWh`.
- A 120 km route consumes `24 kWh`; final SOC is `(48 − 24)/60 = 40%`, feasible.
- A 190 km route consumes `38 kWh`; final SOC is `16.7%`, infeasible.
- Required stored charge = `38 − 36 = 2 kWh`.
- At 90% charging efficiency and 50 kW nominal power, grid energy is `2/0.9 = 2.22 kWh`, requiring about `2.7 minutes` before any scheduling overhead.

The assignment cannot be accepted until that charge interval is also reachable and conflict-free.

## Solver recommendation

Use OR-Tools CP-SAT for the coupled MVP model, OR-Tools Routing for route sequencing where useful, and a deterministic earliest-deadline/first-feasible strategy as the baseline. MILP solvers are viable but less convenient for interval/no-overlap constraints. Greedy/local search is a baseline, warm start, or bounded repair—not the sole optimizer.
