"""Immutable inputs and outputs for the EV energy model.

The public API uses SI units internally: metres, seconds, kilograms, pascals,
watts, joules, and fractions. Energy outputs additionally expose kWh because
that is the operational reporting unit.
"""

from dataclasses import dataclass, field
from enum import StrEnum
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
    max_motor_mechanical_power_kw: float | None = None
    max_battery_discharge_power_kw: float | None = None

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
        if self.max_motor_mechanical_power_kw is not None:
            _require_nonnegative(
                "max_motor_mechanical_power_kw", self.max_motor_mechanical_power_kw
            )
        if self.max_battery_discharge_power_kw is not None:
            _require_nonnegative(
                "max_battery_discharge_power_kw", self.max_battery_discharge_power_kw
            )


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
    segment_distance_m: float | None = None

    def __post_init__(self) -> None:
        _require_nonnegative("timestamp_s", self.timestamp_s)
        _require_nonnegative("speed_m_s", self.speed_m_s)
        _require_finite("grade_fraction", self.grade_fraction)
        _require_finite("wind_along_route_m_s", self.wind_along_route_m_s)
        if self.segment_distance_m is not None:
            _require_nonnegative("segment_distance_m", self.segment_distance_m)


@dataclass(frozen=True, slots=True)
class InputProvenance:
    """Evidence and uncertainty attached to a simulation."""

    vehicle_parameter_source: str
    route_profile_source: str
    measured_inputs: tuple[str, ...] = ()
    estimated_inputs: tuple[str, ...] = ()
    fallback_assumptions: tuple[str, ...] = ()
    uncertainty_indicators: tuple[str, ...] = ()
    entries: tuple["ProvenanceEntry", ...] = ()


@dataclass(frozen=True, slots=True)
class EnergyModelConfig:
    """Versioned numerical-model configuration."""

    model_version: str = "longitudinal-energy-v1"

    def __post_init__(self) -> None:
        if not self.model_version.strip():
            raise ValueError("model_version cannot be empty")


class InputClassification(StrEnum):
    """How a value entered the model."""

    MEASURED = "MEASURED"
    PROVIDER_ESTIMATED = "PROVIDER_ESTIMATED"
    DERIVED = "DERIVED"
    CONFIGURED_ASSUMPTION = "CONFIGURED_ASSUMPTION"
    UNAVAILABLE = "UNAVAILABLE"


class RouteQuality(StrEnum):
    """Primary quality class for a route estimate."""

    COMPLETE_MEASURED_DRIVE_CYCLE = "COMPLETE_MEASURED_DRIVE_CYCLE"
    COMPLETE_MIXED_DRIVE_CYCLE = "COMPLETE_MIXED_DRIVE_CYCLE"
    PARTIALLY_ESTIMATED_DRIVE_CYCLE = "PARTIALLY_ESTIMATED_DRIVE_CYCLE"
    MISSING_ELEVATION = "MISSING_ELEVATION"
    MISSING_WIND = "MISSING_WIND"
    INCOMPLETE_ROUTE_GEOMETRY = "INCOMPLETE_ROUTE_GEOMETRY"
    PROVENANCE_INCOMPLETE = "PROVENANCE_INCOMPLETE"
    INVALID_OR_INCONSISTENT_SAMPLES = "INVALID_OR_INCONSISTENT_SAMPLES"


class EstimateReliability(StrEnum):
    """Non-statistical reliability interpretation of an estimate."""

    HIGH = "HIGH"
    MODERATE = "MODERATE"
    LOW = "LOW"
    UNAVAILABLE = "UNAVAILABLE"


class SimulationStatus(StrEnum):
    """Primary feasibility outcome for a valid simulation request."""

    ENERGY_FEASIBLE = "ENERGY_FEASIBLE"
    ENERGY_DEFICIT = "ENERGY_DEFICIT"
    ENERGY_RESERVE_VIOLATION = "ENERGY_RESERVE_VIOLATION"
    MOTOR_POWER_VIOLATION = "MOTOR_POWER_VIOLATION"
    BATTERY_POWER_VIOLATION = "BATTERY_POWER_VIOLATION"
    INVALID_INPUT = "INVALID_INPUT"


@dataclass(frozen=True, slots=True)
class PowerViolation:
    """A requested power that exceeds a configured instantaneous limit."""

    interval_index: int
    start_timestamp_s: float
    end_timestamp_s: float
    limit_type: str
    requested_power_kw: float
    available_power_kw: float
    shortfall_kw: float

    def __post_init__(self) -> None:
        if self.interval_index < 0:
            raise ValueError("interval_index must be non-negative")
        if not self.limit_type.strip():
            raise ValueError("limit_type cannot be empty")
        _require_nonnegative("requested_power_kw", self.requested_power_kw)
        _require_nonnegative("available_power_kw", self.available_power_kw)
        _require_nonnegative("shortfall_kw", self.shortfall_kw)


@dataclass(frozen=True, slots=True)
class ProvenanceEntry:
    """Machine-readable provenance for one input or derived value."""

    field_name: str
    classification: InputClassification
    source: str
    detail: str = ""

    def __post_init__(self) -> None:
        if not self.field_name.strip():
            raise ValueError("field_name cannot be empty")
        if not self.source.strip():
            raise ValueError("source cannot be empty")


@dataclass(frozen=True, slots=True)
class SimulationInputs:
    vehicle: VehiclePhysicalParameters
    payload_mass_kg: float
    battery: BatteryParameters
    drive_cycle: tuple[DriveCyclePoint, ...]
    provenance: InputProvenance
    config: EnergyModelConfig = field(default_factory=EnergyModelConfig)
    route_quality: RouteQuality = RouteQuality.PARTIALLY_ESTIMATED_DRIVE_CYCLE
    quality_issues: tuple[str, ...] = ()
    estimate_reliability: EstimateReliability = EstimateReliability.MODERATE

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
    requested_net_battery_energy_delta_kwh: float = 0.0
    requested_battery_discharge_energy_kwh: float = 0.0
    actual_battery_energy_supplied_kwh: float = 0.0
    unserved_battery_energy_kwh: float = 0.0
    regenerative_energy_accepted_kwh: float = 0.0
    requested_motor_power_kw: float = 0.0
    available_motor_power_kw: float | None = None
    motor_power_shortfall_kw: float = 0.0
    requested_battery_discharge_power_kw: float = 0.0
    available_battery_discharge_power_kw: float | None = None
    battery_power_shortfall_kw: float = 0.0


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
    status: SimulationStatus = SimulationStatus.ENERGY_FEASIBLE
    violation_statuses: tuple[SimulationStatus, ...] = ()
    power_violations: tuple[PowerViolation, ...] = ()
    unserved_motor_power_kwh_equivalent: float = 0.0
    unserved_battery_power_kwh_equivalent: float = 0.0
    input_error: str | None = None
    route_quality: RouteQuality = RouteQuality.PARTIALLY_ESTIMATED_DRIVE_CYCLE
    quality_issues: tuple[str, ...] = ()
    estimate_reliability: EstimateReliability = EstimateReliability.MODERATE
    requested_battery_discharge_energy_kwh: float = 0.0
    actual_battery_energy_supplied_kwh: float = 0.0
    unserved_battery_energy_kwh: float = 0.0
    final_stored_energy_kwh: float = 0.0
    actual_net_battery_energy_kwh: float = 0.0
    requested_net_battery_energy_kwh: float = 0.0
