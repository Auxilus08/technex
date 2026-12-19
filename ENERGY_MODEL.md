# EV Energy Simulation Model

## Status

Phase 3 first milestone is implemented as an isolated deterministic Python
domain engine under `backend/app/energy`. It is not a measured-consumption
model and has not been validated against FASTSim or telemetry. It does not
implement charging schedules, assignment, routing, or degradation.

## Boundaries and provenance

The engine accepts immutable Python dataclasses and returns immutable result
dataclasses. It imports no FastAPI, SQLAlchemy, PostgreSQL, frontend, routing,
or optimization code. Database/API adapters convert stored percentage values
to SOC fractions at the boundary.

Every input includes `InputProvenance` with vehicle-parameter source, route
profile source, measured fields, estimated fields, fallback assumptions, and
uncertainty indicators. Results retain that provenance and a versioned model
identifier.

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

The current milestone has no separate motor propulsion or battery
discharge-power fields, so it does not claim peak-power feasibility.

## SOC and feasibility

```text
S0 = usable_capacity_kwh × initial_soc
reserve_energy = usable_capacity_kwh × minimum_reserve_soc
S_next = S_current - battery_energy_delta
```

The result reports SOC after every interval and the first interval below
reserve. If discharge would take stored energy below zero, the result is
infeasible and exposes `energy_deficit_kwh`; bounded SOC is not a silent claim
that the route was executable. Regeneration is capped by capacity headroom, so
SOC cannot exceed 1.0. Initial SOC below reserve is returned as an infeasible
simulation with first violation interval 0.

Battery capacity is explicitly usable capacity. Nominal capacity is not
substituted. Battery degradation is not estimated.

## Known limitations

- No measured telemetry calibration or FASTSim comparison has been run.
- No temperature, state-of-health, voltage, nonlinear charge, or regen curves.
- No motor propulsion, inverter, or battery discharge-power limit in the input.
- Vehicle parameters are fixed over the drive cycle.
- Midpoint integration can miss sharp transients at coarse sampling intervals.
