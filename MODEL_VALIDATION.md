# Energy Model Validation Plan

## Current evidence

The Phase 3 milestone has deterministic unit and invariant tests for force
monotonicity, grade, wind-relative drag, auxiliary load, bounded regeneration,
SOC reserve violations, invalid inputs, determinism, and energy accounting.
These establish software invariants, not real-world accuracy. No benchmark
result is claimed.

## FASTSim reference investigation

NREL FASTSim is an appropriate independent reference for comparable vehicle
longitudinal simulations, but it is not treated as ground truth. It remains
outside the mandatory runtime dependency set. Installation and execution were
not performed in this restricted sandbox.

Fair comparison requires matching vehicle class and specifications, the same
time-stamped speed/grade/wind traces, auxiliary-load assumptions, initial SOC,
reserve policy, and measurement boundary. Wheel energy, battery discharge, and
grid energy must not be compared across different boundaries.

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

