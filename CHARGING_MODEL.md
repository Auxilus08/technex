# EVOLVE Charging Simulation Model

## Status and scope

This document now contains the Phase 4.2 charging-session implementation
contract. The isolated simulator is implemented under
`backend/app/charging`. Database migrations, API endpoints and optimization
logic remain out of scope.

The charging simulator will be a pure domain module. It will consume a
validated vehicle/battery state, a charging asset snapshot, a requested
session window and a charging-curve model, then return an immutable result.
It will not select routes, assign deliveries, reserve connectors, or mutate
database state.

### Phase 4.3 availability boundary

The implemented Phase 4.3 validator is the separate fixed-session coexistence
boundary in `backend/app/charging/availability.py`. It validates connector and
vehicle exclusivity, availability windows, maintenance/reservations, connector
compatibility, explicit connector rated power and `PowerBasis`, and station
shared-capacity aggregation. Its immutable result carries validator version
`charging-capacity-v1`. Known incompatibility or a valid session above a
connector rating is `INFEASIBLE`; missing or blocked infrastructure is
`UNAVAILABLE`; malformed snapshot data, including duplicate vehicle IDs or
invalid power specifications, is `INVALID_INPUT`. It does not allocate,
reschedule or optimize sessions; the Phase 4.4.2.2-C selector handles discrete feasibility separately.

## Boundary and units

External adapters may use database percentages and timestamps, but the domain
boundary uses:

| Quantity | Unit and convention |
|---|---|
| Battery energy and capacity | kWh of stored battery energy |
| Station/grid energy | kWh delivered upstream of charging losses |
| Power | kW; non-negative charging power |
| Time and duration | timezone-aware instants at adapters; seconds in pure calculations |
| SOC | fraction in `[0, 1]`, never percentage points |
| Current and voltage | A and V when a connector model needs them |
| Efficiency | fraction in `(0, 1]` |

All energy boundaries must be named. `grid_energy_kwh`,
`station_delivered_energy_kwh` and `battery_stored_energy_kwh` are not
interchangeable. The Phase 3 engine reports battery energy and remains the
source of route energy demand; charging adds stored energy and its upstream
losses.

The result contract should expose separate dimensions rather than one
ambiguous Boolean: validity (`VALID` or `INVALID`), availability (`AVAILABLE`,
`UNAVAILABLE` or `UNKNOWN`), feasibility (`FEASIBLE`, `INFEASIBLE` or
`NOT_EVALUATED`) and completion (`COMPLETE`, `PARTIAL`, `INTERRUPTED`,
`FAILED` or `CANCELLED`). Missing connector data is unavailable information;
known connector incompatibility is a valid but infeasible request. Solver or
persistence failure is not physical infeasibility.

`start` and `end` are nullable for results that never started.

## Proposed immutable contracts

The following are proposed domain structures, not implemented classes yet.
Names are illustrative but the semantics are normative.

```python
class ChargingMode(StrEnum):
    AC = "AC"
    DC = "DC"


class ChargingCurvePoint:
    soc_fraction: float
    max_battery_power_kw: float


class ChargingCurve:
    mode: ChargingMode
    points: tuple[ChargingCurvePoint, ...]  # strictly increasing SOC
    source: str
    model_version: str


class ChargingVehicleLimits:
    vehicle_id: str
    usable_capacity_kwh: float
    initial_soc: float
    maximum_soc: float
    maximum_battery_charge_power_kw: float
    compatible_connector_types: frozenset[str]
    charging_curve: ChargingCurve | None


class ChargingConnectorSpec:
    station_id: str
    connector_id: str
    connector_type: str
    mode: ChargingMode
    rated_power_kw: float
    available_from: datetime | None
    available_until: datetime | None


class ChargingStationSpec:
    station_id: str
    shared_power_limit_kw: float | None
    connectors: tuple[ChargingConnectorSpec, ...]
    operating_windows: tuple[TimeWindow, ...]


class ChargingSessionRequest:
    vehicle: ChargingVehicleLimits
    station: ChargingStationSpec
    connector_id: str
    requested_start: datetime
    latest_end: datetime
    target_soc: float
    minimum_soc_after_session: float | None
    session_id: str
    curve_fallback_policy: CurveFallbackPolicy


class ChargingSessionResult:
    status: ChargingSessionStatus
    start: datetime | None
    end: datetime | None
    initial_soc: float
    final_soc: float
    requested_energy_kwh: float
    battery_stored_energy_kwh: float
    station_delivered_energy_kwh: float
    grid_energy_kwh: float
    charging_loss_kwh: float
    effective_power_trace: tuple[PowerInterval, ...]
    diagnostics: tuple[ChargingDiagnostic, ...]
    model_version: str
    curve_source: str | None
    curve_model_version: str | None
    provenance: ChargingProvenance
```

The real implementation should use frozen typed dataclasses and explicit
validation, following the Phase 3 energy-engine convention. A result must
carry the asset snapshot, curve provenance and assumptions used to produce it.

### Implemented Phase 4.2 behavior

`simulate_charging_session()` accepts one fixed, timezone-aware session window
and performs deterministic analytical integration over piecewise-linear
battery-side curve segments. It splits at both curve breakpoints and crossings
with constant power limits, then truncates the final segment at `latest_end`.
The configured tolerances default to `soc_tolerance=1e-12`,
`energy_tolerance_kwh=1e-12`, `power_tolerance_kw=1e-10` and
`time_tolerance_s=1e-9`. They remain in their native units. It does not allocate
connectors, wait in a queue, or coordinate multiple sessions. The safe wrapper
returns `FAILED` for an unexpected calculation exception; normal validation
returns the typed status and diagnostic rather than silently accepting input.

### Phase 4.4.2.2-C trace extension

Each `ChargingPowerInterval` represents a half-open piece of the analytical
integration. The following fields are in kW.

- `battery_power_kw` is stored battery energy divided by piece duration in hours.
- `station_power_kw` is the corresponding average upstream power at the declared
  station boundary. It equals the battery average divided by efficiency η.
- `station_peak_power_kw` is an upper bound on simultaneous demand at that same
  boundary throughout the piece. For non-increasing curve C, initial piece SOC
  z and constant battery-side limits L, the battery peak is min(C(z), min L).
  L includes the station, connector and any vehicle interface and battery limits.
  Convert GRID_INPUT limits to battery kW by multiplying by η, then divide
  the battery peak by η to return to the grid. BATTERY_OUTPUT requires η = 1.
  The implementation computes the equivalent minimum directly at the station
  boundary to avoid converting a declared limit through η twice at a watt
  boundary. These rules apply to AC and DC, including a truncated final piece.

Only averages integrate to piece energy. Peaks bound capacity and can overstate
load during taper. This extension preserves the charging-session-v1 integration,
durations, SOC, losses and trace averages. Legacy traces may omit the new field
for reading. Scheduling requires a positive finite peak for every positive
interval, at least the average within 1e-10 kW. There is no average fallback.
The bound depends on the current monotone curve and constant limits. It
does not model electrical transients or establish empirical accuracy.

## Energy and power equations

For usable battery capacity `B`, initial SOC `s0` and target SOC `st`:

```text
requested_battery_energy = max(0, B × (st − s0))
```

If a session must preserve a minimum post-session SOC `smin`, use
`max(st, smin)` as the effective target. A request with `st > 1`, `st < 0`,
or an initial SOC outside `[0, 1]` is invalid. A target equal to the initial
SOC is a valid zero-energy request.

At each time interval, effective battery-side charging power is:

```text
P_battery(t) = min(
    P_vehicle_acceptance(t),
    P_curve(SOC(t)),
    P_connector_to_battery(t),
    P_station_remaining_to_battery(t),
    P_other_declared_limit(t)  # only if supplied
)
```

All terms in this minimum must be expressed at the battery-storage boundary.
Grid-side station limits must be converted through the declared efficiency
model before they are compared or summed with battery-side limits.

`P_station_remaining` is a shared-resource limit, not necessarily the
connector rating. The connector's rated power is an upper bound and is never
treated as proof of delivered power. If the connector and vehicle are AC,
conversion is represented explicitly:

```text
P_battery = P_ac_at_connector × η_ac_vehicle
```

For DC charging, the rectifier is station-side and the contract must identify
whether the connector power is measured before or after that conversion. The
MVP should use one declared boundary per connector and reject ambiguous
specifications. If `η` is constant for a segment:

```text
station_delivered_energy = ∫ P_station(t) dt
battery_stored_energy = ∫ P_battery(t) dt
charging_loss = station_delivered_energy − battery_stored_energy
```

When station-delivered energy is the upstream boundary, `grid_energy_kwh` is
equal to it unless a separate station-side loss is explicitly modeled. Never
report battery-stored energy as grid energy.

SOC evolves as:

```text
S_next = S_current + P_battery × Δt / 3600
SOC_next = S_next / B
```

The final interval is shortened or the session ends when the target energy is
reached. Numerical integration must not overshoot target SOC or capacity.
Charging duration is the sum of simulated interval durations, not
`energy / rated_power` unless the curve and all limits are constant and the
result is proven equivalent.

## Curves and missing specifications

A charging curve is a monotone SOC-indexed upper envelope with finite points;
linear interpolation is the initial deterministic policy. A curve may include
an explicit terminal taper. Curves are never extrapolated beyond their
declared SOC domain without a declared fallback.

The preferred policy is:

1. Use a vehicle/charger-specific measured or manufacturer curve.
2. Use a documented provider curve only when its source and model version are
   retained.
3. Use a configured constant-power fallback only when the caller explicitly
   enables it and records the assumption.
4. Otherwise return `MISSING_CHARGING_CURVE` rather than inventing a curve.

The fallback is an engineering assumption, not validation or a universal
charging behavior. Battery temperature, state of health, voltage, and
degradation are out of scope unless supplied as separate bounded inputs.

The Phase 4.2 implementation requires a complete `[0, 1]` curve for a normal
session. A missing curve returns `UNAVAILABLE`; a caller may explicitly enable
the constant-power fallback, in which case the result records its source,
justification and assumption.

## AC/DC distinction

AC and DC are separate modes because the conversion boundary and limiting
component differ. AC sessions require an onboard-AC-converter limit and an AC
efficiency or loss model. DC sessions require a station-side converter
boundary and a battery-side acceptance limit. A connector record without mode
or with incompatible mode is invalid for simulation. The simulator must
report which boundary each power and energy value uses.

## Status and diagnostics

Charging status is separate from Phase 3 route feasibility:

```text
INVALID_INPUT
UNAVAILABLE
INFEASIBLE
PARTIAL
COMPLETE
FAILED
CANCELLED
```

The implemented simulator uses the typed status names above. Conditions such
as `ALREADY_AT_TARGET`, `MISSING_CHARGING_CURVE`, `INCOMPATIBLE_CONNECTOR`
and `INSUFFICIENT_TIME` are diagnostic codes, not additional statuses.

`CANCELLED` is reserved for a future scheduler/run lifecycle; a synchronous
Phase 4.2 session has no cancellation input.

`PARTIAL` means the session delivered a measured/simulated positive amount but
did not reach target SOC. It is not feasible for a caller that requires the
target. `INVALID_INPUT` covers malformed values. Missing or stale asset data
is `UNAVAILABLE`; known incompatible assets or insufficient time with valid
data are `INFEASIBLE`. A completed session must satisfy all requested target
and time constraints.

Session timestamps are timezone-aware at the adapter boundary and normalized
to one planning epoch. Physical intervals are half-open `[start, end)`;
touching sessions are compatible, while positive overlap is not. Station
operating windows must be expanded into date-specific intervals so overnight
windows and daylight-saving transitions are not inferred from bare `time`
values.

## Accounting invariants

For every valid session:

```text
requested_battery_energy = battery_stored_energy + unserved_battery_energy
station_delivered_energy = battery_stored_energy + charging_loss
charging_loss >= 0
0 <= initial_soc <= final_soc <= target_soc <= 1
0 <= stored_energy <= usable_capacity
```

For a partial or interrupted session, `unserved_battery_energy` is explicit.
For a zero-energy request, all three energy quantities are zero and the
session is complete if the connector/request metadata is valid.

Power and occupancy intervals are half-open `[start, end)`, avoiding a false
conflict when one session ends exactly as another begins.

The implemented result additionally exposes `validity`, `availability`,
`feasibility`, `completion`, `curve_source`, `curve_model_version`, and
`assumptions`. `COMPLETE` is returned only when the effective target is
reached. A positive partial charge before the fixed window ends is `PARTIAL`
with explicit unserved energy; malformed data is `INVALID_INPUT`, missing
assets/specifications are `UNAVAILABLE`, and known timing/compatibility
constraints are `INFEASIBLE`.

## Integration with Phase 3

The Phase 3 simulator remains authoritative for route energy demand,
reserve violations, power violations and route-input quality. A future
planner should:

1. Simulate the route and record the required battery energy and SOC.
2. Convert an energy shortfall into a charging request using usable capacity.
3. Simulate candidate charging sessions with this charging contract.
4. Re-simulate the full route/charge sequence and independently verify SOC,
   reserve, power and timing before publishing a plan.

Charging must not mutate a `SimulationInputs` or retroactively make an
infeasible route simulation appear feasible. It creates a new initial SOC for
the subsequent route segment after the session result is verified.

## Known limitations

No charging curve, temperature model, SOH model, battery degradation model,
vehicle telematics adapter, station reservation store, or empirical accuracy
claim is provided by this design. Rated connector power and the existing
`BatterySpec.max_charge_power_kw` are insufficient by themselves to represent
all charging behavior; Phase 4 implementation must add an explicit adapter or
schema extension before relying on those fields operationally.
