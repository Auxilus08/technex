# Energy Model Validation Plan

## Phase 3.4 acceptance verdict

**ACCEPT WITH CAVEATS** for the tested working tree.

The isolated engine passed the Phase 3.4 acceptance checks: deterministic
energy accounting, route/provenance contracts, power feasibility, SOC/reserve
diagnostics, bounded scenarios and sensitivity analysis. This verdict is not a
FASTSim benchmark, telemetry validation or production release certification.

Known acceptance caveats are explicit caller-configurable distance
reconciliation tolerance, caller-declared sensitivity availability, and
caller-supplied engineering scenario bounds that are not calibrated statistical
uncertainty.

## Current evidence

The Phase 3.4 accepted working tree has deterministic unit and invariant tests
for force
monotonicity, grade, wind-relative drag, auxiliary load, bounded regeneration,
SOC reserve and depletion behavior, route validation, provenance, quality
classification, bounded scenarios, sensitivity analysis, invalid inputs,
determinism, and energy accounting. These establish software invariants, not
real-world accuracy. No benchmark result is claimed.

The suite verifies that zero reserve does not make an energy deficit feasible,
exact zero-SOC completion is not an energy deficit, and reserve violations
remain distinguishable from unmet energy demand.

## Route-input validation evidence

The route contract rejects duplicate/non-monotonic timestamps, non-finite or
negative physical values, implausible acceleration, grade outside the policy
bound, and inconsistent supplied distance. Missing grade and wind are rejected
unless an explicit configured fallback policy is passed. Elevation-derived
grade, derived distance, fallback assumptions and provider-estimated fields are
preserved in machine-readable provenance and quality output.

Complete physical values without explicit field provenance are classified as
`PROVENANCE_INCOMPLETE`, never as measured/high quality. Explicit elevation
and grade are cross-checked within the configured absolute grade tolerance;
contradictions are rejected. Supplied segment distances are preserved in the
normalized drive cycle and must agree with the time-speed distance under the
active policy.

Quality classifications are deterministic labels describing available inputs;
they are not calibrated accuracy scores. No measured route or wind dataset is
included in this milestone.

## Uncertainty and sensitivity evidence

Scenario tests use caller-supplied bounds and verify repeatability, recorded
justifications, nominal-value validation, complete-scenario semantics,
missing-bound limitations and parameter-specific output changes. Sensitivity
tests change one parameter at a time from an unchanged baseline and record
both parameter values. Results are bounded engineering scenarios, not
confidence intervals or empirical error bars. No universal uncertainty
percentage is used.

## FASTSim reference investigation

NREL FASTSim is an appropriate independent reference for comparable vehicle
longitudinal simulations, but it is not treated as ground truth. Its current
documentation describes conventional, hybrid, plug-in hybrid, battery-electric,
and fuel-cell powertrains, with use across light-, medium-, and heavy-duty
vehicles. It supports built-in and custom vehicle models and time-series drive
cycles. See the [FASTSim overview](https://natlabrockies.github.io/fastsim/),
[vehicle model documentation](https://natlabrockies.github.io/fastsim/vehicle/),
and [drive-cycle documentation](https://natlabrockies.github.io/fastsim/drive-cycle/).

The package is not installed in this environment:

```text
ModuleNotFoundError: No module named 'fastsim'
```

Installation was not attempted as a mandatory project dependency because the
runtime must remain independently reproducible without an external reference
tool and the environment has no reliable package-index access.

FASTSim vehicle inputs include total mass, auxiliary load, powertrain type,
drag and component parameters, battery usable energy/power limits, SOC limits,
motor power, and component efficiencies. Its drive-cycle inputs include time,
speed, and grade; ambient temperature is optional for thermal models. FASTSim
derives distance and elevation from the cycle. Wind must be held at a documented
common assumption because it is not part of the minimum cycle contract.

Fair comparison requires matching vehicle class and specifications, the same
time-stamped speed/grade traces, wind and auxiliary-load assumptions, initial
SOC, reserve policy, and measurement boundary. Wheel energy, battery discharge,
and grid energy must not be compared across different boundaries.

For matched runs, report:

```text
MAE = mean(abs(model_value - reference_value))
RMSE = sqrt(mean((model_value - reference_value)^2))
```

Report units, sample alignment, route duration, and whether values are wheel,
battery, or grid-side. Report SOC error only where SOC definitions match.
Explain differences caused by thermal models, accessory loads, regen controls,
transmission losses, discretization, or undocumented reference defaults.

Before any production accuracy claim, preserve versioned inputs, FASTSim
version/configuration, serialized outputs, comparison scripts, MAE/RMSE by
drive cycle and vehicle class, residual summaries, and measured telemetry where
available.

## Reproducible harness design

The future harness should be an optional command under a separate validation
environment, not imported by `backend.app.energy`:

1. Load a matching FASTSim BEV vehicle or a custom vehicle YAML.
2. Convert the same timestamped speed/grade fixture to FASTSim cycle fields.
3. Apply identical mass, auxiliary, efficiency, motor/battery power, SOC, and
   reserve assumptions at the closest supported boundaries.
4. Run FASTSim with a single explicit initial-SOC simulation mode and preserve
   the exact version/configuration.
5. Run this engine on the same fixture and export wheel, battery, SOC, and
   interval power series.
6. Compare aligned samples using MAE and RMSE, separately for energy and SOC.
7. Report discrepancies from control strategy, component-efficiency curves,
   regen limits, thermal behavior, and integration resolution.

No FASTSim benchmark result is claimed in this milestone.

