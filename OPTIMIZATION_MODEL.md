# Optimization Model

## Status

Phase 1.6 technical specification; no implementation has started.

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

Use 5- or 15-minute slots initially. Decision variables select station, connector, start slot, duration, and charge energy. Enforce connector no-overlap, station power/capacity, operating hours, vehicle availability, SOC reserve, and delivery timing. CP-SAT optional intervals/cumulative resources are appropriate.

The discrete model can have `O(V×S×C×T)` binary variables, so cap fleet size, candidate stations, horizon, time resolution, and solver runtime.

## Stage G — Conflict and infeasibility handling

1. Reject invalid input.
2. Remove statically impossible candidates.
3. Solve with hard constraints.
4. Attempt bounded repairs: alternate vehicle, route, station, earlier charging, or resequencing.
5. If no complete plan exists, return explicit `PARTIAL` or `INFEASIBLE` output.

Never silently relax a hard constraint. A separate diagnostic-relaxation mode may use high-penalty slack variables, but it must never be published as feasible.

## Objective

Let `L` be lateness, `E` energy, `D` distance, `W` charging wait, `N` charging sessions, `B_w` a labeled battery-wear proxy, and `U` unassigned deliveries:

```text
minimize Z = wL·L_norm + wE·E_norm + wD·D_norm
           + wW·W_norm + wN·N_norm + wB·Bw_norm + wU·U_norm
```

Normalize each component by a scenario reference or safe epsilon. Recommended lexicographic priority is: zero hard violations, minimize unassigned deliveries, minimize lateness, then energy/distance, charging wait/sessions, and wear proxy. Store raw values, normalized values, weights, solver status, and model version with every run.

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
