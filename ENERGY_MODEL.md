# EV Energy Simulation Model

## Status

Phase 3.4 is accepted with caveats as an isolated deterministic Python
domain engine under `backend/app/energy`. It is not a measured-consumption
model and has not been validated against FASTSim or telemetry. It does not
implement charging schedules, assignment, routing, or degradation.

Acceptance applies to the tested working tree. It does not constitute
production release approval or empirical physical validation.

## Boundaries and provenance

The engine accepts immutable Python dataclasses and returns immutable result
dataclasses. It imports no FastAPI, SQLAlchemy, PostgreSQL, frontend, routing,
or optimization code. Database/API adapters convert stored percentage values
to SOC fractions at the boundary.

Every input includes `InputProvenance` with vehicle-parameter source, route
profile source, measured fields, estimated fields, fallback assumptions, and
uncertainty indicators. Results retain that provenance and a versioned model
identifier.

## Stable integration contract

Future charging and fleet-optimization modules should integrate through these
pure domain contracts rather than reaching into implementation details:

- `VehiclePhysicalParameters`, `BatteryParameters`, `DriveCyclePoint`,
  `SimulationInputs` and `RouteInput` are immutable inputs. Internal units are
  kg, m, s, m/s, N, kW and kWh as documented; SOC and efficiencies are fractions.
- `RouteInput.normalize()` validates timestamps, speed, acceleration, grade,
  elevation, wind, segment distance and provenance. It returns normalized
  drive-cycle points, route quality, reliability and auditable provenance.
- `simulate_drive_cycle()` returns immutable `SimulationResult` and
  `IntervalResult` values. Callers must distinguish route quality/reliability
  from physical feasibility and must inspect `violation_statuses` rather than
  treating a single status as a complete explanation.
- Feasibility statuses include `ENERGY_FEASIBLE`, `ENERGY_DEFICIT`,
  `ENERGY_RESERVE_VIOLATION`, `MOTOR_POWER_VIOLATION`,
  `BATTERY_POWER_VIOLATION` and `INVALID_INPUT`.
- Energy accounting invariants are
  `requested_discharge = actual_supplied + unserved` and
  `stored_next = stored_before - actual_supplied + accepted_regeneration`.
- `simulate_bounded_scenarios()` accepts caller-supplied, justified engineering
  bounds and never presents them as statistical confidence intervals.
  `analyze_sensitivity()` performs independent one-factor perturbations and
  records baseline/perturbed values and justification.
- The model version is carried in `SimulationResult.model_version`. Equal
  immutable inputs, configuration and model version produce deterministic
  outputs.

The contract deliberately does not provide charging, assignment, routing or
database persistence behavior. Those future modules must independently
validate their inputs and re-simulate plans through this contract.

## Units and signs

SI units are used internally: mass kg, distance m, time s, speed/wind m/s,
force N, power kW in reporting, energy kWh in reporting, and SOC/efficiencies
as fractions in `[0, 1]`. Grade is rise/run. Wind is positive in the direction
of travel:

```text
v_rel = v_vehicle - v_wind_along_route
```

Positive battery energy delta means energy drawn from the battery. Positive
wheel power is propulsion demand. Negative wheel power is braking potential;
it is never allowed to create more battery energy than bounded regeneration.

## Drive-cycle inputs and integration

The route is a time-ordered drive cycle. Each interval uses endpoint-derived
constant acceleration, midpoint speed, midpoint grade, and midpoint wind:

```text
dt = t[i+1] - t[i]
v_mid = (v[i] + v[i+1]) / 2
a = (v[i+1] - v[i]) / dt
grade_mid = (grade[i] + grade[i+1]) / 2
```

Timestamps must be strictly increasing; speed and mass cannot be negative.
Distance-only routes are not presented as measured drive-cycle simulations.
Rotational inertia is omitted because no required inertia parameters exist.

Power is treated as constant per interval and integrated as
`energy_kwh = power_kw × dt_seconds / 3600`.

### Route input contract

`RouteInput` and `RouteSample` are the boundary contract for route data. A
sample contains timestamp (s), speed (m/s), optional elevation (m), optional
grade (rise/run), optional segment distance (m), and optional signed
along-route wind (m/s). Negative along-route wind is a headwind. Missing values
are represented by `None`, never by a measured zero.

`RouteValidationPolicy` requires strictly increasing timestamps, finite
non-negative speed and distance, bounded acceleration and grade, and checks
provided segment distance against speed-time distance. The default policy
requires exact agreement; a nonzero tolerance is an explicit caller choice.
Normalized segment distance is preserved and is the canonical route distance
for route reporting and grade derivation. The time-resolved speed profile is
the canonical basis for force integration, so disagreement is rejected by
default rather than silently mixing bases. Missing grade or wind is rejected
by default. A caller may explicitly enable a zero-grade or zero-wind configured
assumption; that assumption is recorded in provenance and reduces reliability.
No elevation or wind measurement is invented. A segment distance on the first
sample is invalid because distances belong to the interval ending at the
current sample.
If a caller explicitly enables nonzero distance tolerance, the normalized
quality issues record that reconciliation occurred.

Distance derived from speed and time supports a time-resolved simulation but is
classified as incomplete route geometry rather than measured geometry.

The contract distinguishes malformed input, such as duplicate timestamps,
non-finite values, implausible acceleration, invalid grade, or contradictory
distance, from valid-but-incomplete input accepted under an explicit policy.

### Provenance and route quality

Route fields may carry `MEASURED`, `PROVIDER_ESTIMATED`, `DERIVED`,
`CONFIGURED_ASSUMPTION`, or `UNAVAILABLE` provenance. Normalization returns
machine-readable provenance, quality issues, derived fields and fallback
assumptions. Quality classification is separate from physical feasibility:
For raw `RouteInput` values, `DERIVED` is reserved for the normalizer’s output;
callers must label supplied values by their actual source classification.

- `COMPLETE_MEASURED_DRIVE_CYCLE`
- `COMPLETE_MIXED_DRIVE_CYCLE`
- `PARTIALLY_ESTIMATED_DRIVE_CYCLE`
- `INCOMPLETE_ROUTE_GEOMETRY`
- `PROVENANCE_INCOMPLETE`
- `MISSING_ELEVATION`
- `MISSING_WIND`
- `INVALID_OR_INCONSISTENT_SAMPLES`

Reliability is a non-statistical label (`HIGH`, `MODERATE`, `LOW`, or
`UNAVAILABLE`), not a confidence level.

## Longitudinal dynamics

For `theta = atan(grade_mid)` and `m = curb_mass + payload_mass`:

```text
F_roll  = m × g × Crr × cos(theta)
F_aero  = 0.5 × rho × Cd × A × v_rel × abs(v_rel)
F_grade = m × g × sin(theta)
F_accel = m × a
F_total = F_roll + F_aero + F_grade + F_accel
P_wheel = F_total × v_mid
```

The force contributions are signed scalar values in the route direction. The
aerodynamic term accounts for headwind and tailwind.

## Battery-side power and regeneration

For positive wheel power:

```text
E_propulsion = (P_wheel / drivetrain_efficiency) × dt
E_battery_delta = E_propulsion + E_auxiliary
```

For negative wheel power, `P_braking = -P_wheel`. Stored regenerative power is
bounded by:

```text
P_regen_battery = min(
    P_braking × regenerative_efficiency,
    max_regen_power,
    max_battery_charge_power,
    battery_headroom / dt
)
```

`max_regen_power_kw` is a wheel-side mechanical capture limit;
`max_battery_charge_power_kw` is a battery-side acceptance limit. Auxiliary
power remains a battery draw during braking. Uncaptured braking energy is
reported as friction-braking energy.

The engine exposes separate motor and battery discharge-power diagnostics and
does not claim peak-power feasibility when those limits are absent.

## Power feasibility and status semantics

`max_motor_mechanical_power_kw` is an optional wheel-side mechanical output
limit. It is compared directly with positive requested wheel power. The model's
single drivetrain efficiency is an aggregate battery-to-wheel efficiency; it
translates the requested wheel power to battery demand, but is not used to
invent a separate motor-shaft limit.

`max_battery_discharge_power_kw` is an optional battery-side gross discharge
limit. Requested battery discharge is:

```text
P_battery_discharge = max(P_wheel, 0) / drivetrain_efficiency
                       + auxiliary_power
```

Auxiliary load can therefore violate the battery limit even when wheel power is
zero. Regenerative charging is a separate battery direction and is still
bounded by the regeneration and charge-acceptance limits.

Power limits are feasibility checks, not trajectory clamps. The requested
speed, force, propulsion energy, and battery energy remain in the result. Each
violation records interval, requested power, available power, and shortfall.
The integrated `*_power_kwh_equivalent` fields describe shortfall exposure and
are not subtracted from requested energy accounting.

Valid simulations use these statuses:

- `ENERGY_FEASIBLE`
- `ENERGY_DEFICIT`
- `ENERGY_RESERVE_VIOLATION`
- `MOTOR_POWER_VIOLATION`
- `BATTERY_POWER_VIOLATION`
- `INVALID_INPUT`

`violation_statuses` is authoritative when multiple failures occur. The
summary `status` uses deterministic precedence: motor power, battery power,
energy deficit, then reserve. A positive energy deficit is always infeasible,
including when configured reserve is zero. A route ending exactly at zero SOC
without unmet demand has no energy-deficit status. Reserve compliance,
physical feasibility, route quality and estimate reliability remain separate
result fields. Malformed dataclass inputs continue to raise `ValueError` at the
typed boundary; `INVALID_INPUT` is reserved for the result-returning adapter.

## SOC and feasibility

```text
S0 = usable_capacity_kwh × initial_soc
reserve_energy = usable_capacity_kwh × minimum_reserve_soc
S_next = S_current - battery_energy_delta
```

For each interval, the accounting also reports:

```text
requested_discharge = actual_supplied + unserved
stored_next = stored_before - actual_supplied + accepted_regeneration
```

`energy_deficit_kwh` and `unserved_battery_energy_kwh` are cumulative unserved
requested discharge energy. `net_battery_energy_kwh` and
`actual_net_battery_energy_kwh` represent actual net battery energy supplied;
`requested_net_battery_energy_kwh` represents requested net trajectory demand.
Later regeneration does not retroactively serve an earlier deficit, and the
result remains infeasible.

The result reports SOC after every interval and the first interval below
reserve. If discharge would take stored energy below zero, the result is
infeasible and exposes `energy_deficit_kwh`; bounded SOC is not a silent claim
that the route was executable. Regeneration is capped by capacity headroom, so
SOC cannot exceed 1.0. Initial SOC below reserve is returned as an infeasible
simulation with first violation interval 0.

Battery capacity is explicitly usable capacity. Nominal capacity is not
substituted. Battery degradation is not estimated.

## Deterministic uncertainty scenarios

`simulate_bounded_scenarios` accepts caller-supplied `ScenarioParameterBound`
values and runs nominal, conservative and optionally optimistic scenarios.
Bounds require a source, justification and assumptions. Supported parameters
include payload, rolling resistance, drag, frontal area, speed profile scale,
grade offset, auxiliary load and drivetrain efficiency.

The implementation does not supply universal percentage margins, infer
statistical distributions, or call scenario ranges confidence intervals. If any
bound needed for a conservative or optimistic scenario is unavailable, that
complete scenario is omitted and the limitation is returned. Partial parameter
combinations are never labelled as complete conservative or optimistic
scenarios. Declared nominal values are checked against actual simulation
inputs.
Scenario values are applied explicitly and recorded with each result. Parameter
effects can interact with braking, regeneration and SOC limits, so scenario
ordering is not assumed globally.

`analyze_sensitivity` runs one-factor perturbations from the same nominal
input. It reports baseline and perturbed parameter values, results, the changed
parameter and justification. A parameter may be explicitly marked unavailable
or not independently identifiable; it is reported without running a fabricated
perturbation.

## Known limitations

- No measured telemetry calibration or FASTSim comparison has been run.
- No temperature, state-of-health, voltage, nonlinear charge, or regen curves.
- Motor and battery discharge limits are optional and are feasibility checks,
  not a full inverter or control model.
- Vehicle parameters are fixed over the drive cycle.
- Midpoint integration can miss sharp transients at coarse sampling intervals.
- Route quality labels and scenario bounds are not calibrated against telemetry.
- No live routing provider, elevation service, wind forecast, or geometry
  reconstruction is included.
