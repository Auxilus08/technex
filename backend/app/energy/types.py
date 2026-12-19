"""Immutable inputs and outputs for the EV energy model.

The public API uses SI units internally: metres, seconds, kilograms, pascals,
watts, joules, and fractions. Energy outputs additionally expose kWh because
that is the operational reporting unit.
"""

from dataclasses import dataclass, field
from math import isfinite


def _require_finite(name: str, value: float) -> float:
    if not isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def _require_nonnegative(name: str, value: float) -> float:
    _require_finite(name, value)
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    return value


def _require_positive(name: str, value: float) -> float:
    _require_finite(name, value)
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _require_fraction(name: str, value: float, *, allow_zero: bool = True) -> float:
    _require_finite(name, value)
    lower = 0.0 if allow_zero else 1e-15
    if value < lower or value > 1.0:
        raise ValueError(f"{name} must be in [{lower}, 1]")
    return value


@dataclass(frozen=True, slots=True)
class VehiclePhysicalParameters:
    """Vehicle and environment parameters used by longitudinal dynamics."""

    curb_mass_kg: float
    frontal_area_m2: float
    drag_coefficient: float
    rolling_resistance_coefficient: float
    drivetrain_efficiency: float
    regenerative_efficiency: float
    max_regen_power_kw: float
    max_battery_charge_power_kw: float
    auxiliary_power_kw: float = 0.0
    air_density_kg_m3: float = 1.225
    gravity_m_s2: float = 9.80665

    def __post_init__(self) -> None:
        _require_positive("curb_mass_kg", self.curb_mass_kg)
        _require_positive("frontal_area_m2", self.frontal_area_m2)
        _require_nonnegative("drag_coefficient", self.drag_coefficient)
        _require_nonnegative("rolling_resistance_coefficient", self.rolling_resistance_coefficient)
        _require_fraction("drivetrain_efficiency", self.drivetrain_efficiency, allow_zero=False)
        _require_fraction("regenerative_efficiency", self.regenerative_efficiency, allow_zero=False)
        _require_nonnegative("max_regen_power_kw", self.max_regen_power_kw)
        _require_nonnegative("max_battery_charge_power_kw", self.max_battery_charge_power_kw)
        _require_nonnegative("auxiliary_power_kw", self.auxiliary_power_kw)
        _require_positive("air_density_kg_m3", self.air_density_kg_m3)
        _require_positive("gravity_m_s2", self.gravity_m_s2)


@dataclass(frozen=True, slots=True)
class BatteryParameters:
    """Battery energy limits; nominal and usable capacity are distinct."""

    usable_capacity_kwh: float
    initial_soc: float
    minimum_reserve_soc: float

    def __post_init__(self) -> None:
        _require_positive("usable_capacity_kwh", self.usable_capacity_kwh)
        _require_fraction("initial_soc", self.initial_soc)
        _require_fraction("minimum_reserve_soc", self.minimum_reserve_soc)


@dataclass(frozen=True, slots=True)
class DriveCyclePoint:
    """A sampled route state. Grade is rise/run and wind is along-route."""

    timestamp_s: float
    speed_m_s: float
    grade_fraction: float = 0.0
    wind_along_route_m_s: float = 0.0

    def __post_init__(self) -> None:
        _require_nonnegative("timestamp_s", self.timestamp_s)
        _require_nonnegative("speed_m_s", self.speed_m_s)
        _require_finite("grade_fraction", self.grade_fraction)
        _require_finite("wind_along_route_m_s", self.wind_along_route_m_s)


@dataclass(frozen=True, slots=True)
class InputProvenance:
    """Evidence and uncertainty attached to a simulation."""

    vehicle_parameter_source: str
    route_profile_source: str
    measured_inputs: tuple[str, ...] = ()
    estimated_inputs: tuple[str, ...] = ()
    fallback_assumptions: tuple[str, ...] = ()
    uncertainty_indicators: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EnergyModelConfig:
    """Versioned numerical-model configuration."""

    model_version: str = "longitudinal-energy-v1"

    def __post_init__(self) -> None:
        if not self.model_version.strip():
            raise ValueError("model_version cannot be empty")


@dataclass(frozen=True, slots=True)
class SimulationInputs:
    vehicle: VehiclePhysicalParameters
    payload_mass_kg: float
    battery: BatteryParameters
    drive_cycle: tuple[DriveCyclePoint, ...]
    provenance: InputProvenance
    config: EnergyModelConfig = field(default_factory=EnergyModelConfig)

    def __post_init__(self) -> None:
        _require_nonnegative("payload_mass_kg", self.payload_mass_kg)
        if len(self.drive_cycle) < 2:
            raise ValueError("drive_cycle must contain at least two points")
        for previous, current in zip(self.drive_cycle, self.drive_cycle[1:], strict=False):
            if current.timestamp_s <= previous.timestamp_s:
                raise ValueError("drive_cycle timestamps must be strictly increasing")


@dataclass(frozen=True, slots=True)
class IntervalResult:
    start_timestamp_s: float
    end_timestamp_s: float
    duration_s: float
    distance_m: float
    acceleration_m_s2: float
    grade_fraction: float
    relative_air_speed_m_s: float
    total_mass_kg: float
    rolling_force_n: float
    aerodynamic_force_n: float
    grade_force_n: float
    acceleration_force_n: float
    total_force_n: float
    wheel_power_kw: float
    auxiliary_energy_kwh: float
    propulsion_energy_kwh: float
    regenerative_energy_kwh: float
    friction_braking_energy_kwh: float
    battery_energy_delta_kwh: float
    energy_deficit_kwh: float
    soc_after: float


@dataclass(frozen=True, slots=True)
class SimulationResult:
    model_version: str
    intervals: tuple[IntervalResult, ...]
    initial_soc: float
    final_soc: float
    minimum_soc: float
    total_distance_km: float
    propulsion_energy_kwh: float
    auxiliary_energy_kwh: float
    regenerative_energy_kwh: float
    friction_braking_energy_kwh: float
    energy_deficit_kwh: float
    net_battery_energy_kwh: float
    feasible: bool
    first_reserve_violation_interval: int | None
    provenance: InputProvenance
