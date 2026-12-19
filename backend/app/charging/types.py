"""Immutable contracts for deterministic EV charging simulation."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from math import isfinite


def _finite(name: str, value: float) -> None:
    if not isfinite(value):
        raise ValueError(f"{name} must be finite")


class ChargingMode(StrEnum):
    AC = "AC"
    DC = "DC"


class PowerBasis(StrEnum):
    """Boundary at which a rated power is specified."""

    GRID_INPUT = "GRID_INPUT"
    BATTERY_OUTPUT = "BATTERY_OUTPUT"


class ChargingStatus(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    UNAVAILABLE = "UNAVAILABLE"
    INFEASIBLE = "INFEASIBLE"
    PARTIAL = "PARTIAL"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ChargingValidity(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"


class ChargingAvailability(StrEnum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


class ChargingFeasibility(StrEnum):
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    NOT_EVALUATED = "NOT_EVALUATED"


class ChargingCompletion(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    INTERRUPTED = "INTERRUPTED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ChargingDiagnosticCode(StrEnum):
    INVALID_CAPACITY = "INVALID_CAPACITY"
    INVALID_SOC = "INVALID_SOC"
    TARGET_SOC_OUT_OF_RANGE = "TARGET_SOC_OUT_OF_RANGE"
    TARGET_BELOW_INITIAL_SOC = "TARGET_BELOW_INITIAL_SOC"
    ALREADY_AT_TARGET = "ALREADY_AT_TARGET"
    TARGET_REACHED = "TARGET_REACHED"
    INVALID_POWER = "INVALID_POWER"
    INVALID_EFFICIENCY = "INVALID_EFFICIENCY"
    INVALID_TIME_WINDOW = "INVALID_TIME_WINDOW"
    INVALID_CHARGING_CURVE = "INVALID_CHARGING_CURVE"
    MISSING_CHARGING_CURVE = "MISSING_CHARGING_CURVE"
    CONFIGURED_CURVE_FALLBACK = "CONFIGURED_CURVE_FALLBACK"
    INCOMPATIBLE_CONNECTOR = "INCOMPATIBLE_CONNECTOR"
    CHARGING_MODE_MISMATCH = "CHARGING_MODE_MISMATCH"
    STATION_UNAVAILABLE = "STATION_UNAVAILABLE"
    CONNECTOR_UNAVAILABLE = "CONNECTOR_UNAVAILABLE"
    MISSING_STATION_POWER_LIMIT = "MISSING_STATION_POWER_LIMIT"
    OUTSIDE_OPERATING_WINDOW = "OUTSIDE_OPERATING_WINDOW"
    INSUFFICIENT_TIME = "INSUFFICIENT_TIME"
    INSUFFICIENT_POWER = "INSUFFICIENT_POWER"
    BATTERY_LIMIT_REACHED = "BATTERY_LIMIT_REACHED"
    SESSION_INTERRUPTED = "SESSION_INTERRUPTED"
    PARTIAL_CHARGE = "PARTIAL_CHARGE"
    NUMERICAL_FAILURE = "NUMERICAL_FAILURE"


@dataclass(frozen=True, slots=True)
class ChargingDiagnostic:
    code: ChargingDiagnosticCode
    detail: str


@dataclass(frozen=True, slots=True)
class ChargingProvenance:
    vehicle_source: str = ""
    station_source: str = ""
    connector_source: str = ""
    efficiency_source: str = ""
    snapshot_id: str = ""
    assumptions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ChargingCurvePoint:
    """Battery-side maximum power at one SOC breakpoint."""

    soc_fraction: float
    max_battery_power_kw: float


@dataclass(frozen=True, slots=True)
class ChargingCurve:
    """Piecewise-linear, battery-side charging power curve."""

    mode: ChargingMode
    points: tuple[ChargingCurvePoint, ...]
    source: str
    model_version: str


@dataclass(frozen=True, slots=True)
class TimeWindow:
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class CurveFallbackPolicy:
    enabled: bool = False
    constant_power_kw: float | None = None
    source: str = "configured fallback"
    justification: str = ""


@dataclass(frozen=True, slots=True)
class ChargingVehicleLimits:
    vehicle_id: str
    usable_capacity_kwh: float
    initial_soc: float
    maximum_battery_charge_power_kw: float | None
    compatible_connector_types: frozenset[str]
    supported_modes: frozenset[ChargingMode]
    max_ac_input_power_kw: float | None = None
    max_dc_input_power_kw: float | None = None
    charging_curve: ChargingCurve | None = None


@dataclass(frozen=True, slots=True)
class ChargingConnectorSpec:
    station_id: str
    connector_id: str
    connector_type: str
    mode: ChargingMode
    rated_power_kw: float
    power_basis: PowerBasis
    efficiency: float
    status: str = "available"
    availability_windows: tuple[TimeWindow, ...] = ()


@dataclass(frozen=True, slots=True)
class ChargingStationSpec:
    station_id: str
    status: str
    shared_power_limit_kw: float | None
    shared_power_basis: PowerBasis | None
    operating_windows: tuple[TimeWindow, ...]
    connectors: tuple[ChargingConnectorSpec, ...]


@dataclass(frozen=True, slots=True)
class ChargingSessionRequest:
    vehicle: ChargingVehicleLimits
    station: ChargingStationSpec
    connector_id: str
    requested_start: datetime
    latest_end: datetime
    target_soc: float
    minimum_soc_after_session: float | None = None
    session_id: str = ""
    curve_fallback_policy: CurveFallbackPolicy = CurveFallbackPolicy()
    provenance: ChargingProvenance = ChargingProvenance()


@dataclass(frozen=True, slots=True)
class ChargingPowerInterval:
    """Half-open simulator piece. Power fields without 'peak' are time averages.

    Battery power is stored energy per hour. Station power is measured at the
    declared connector/station boundary. Only the station peak bounds load.
    Legacy traces without a peak remain readable for energy accounting.
    """

    start: datetime
    end: datetime
    soc_before: float
    soc_after: float
    battery_power_kw: float
    station_power_kw: float
    battery_stored_energy_kwh: float
    station_delivered_energy_kwh: float
    limiting_factors: tuple[str, ...] = ()
    station_peak_power_kw: float | None = None

    def capacity_power_kw(self) -> float:
        peak = self.station_peak_power_kw
        if (
            type(peak) not in (int, float)
            or peak is None
            or not isfinite(peak)
            or peak <= 0
            or peak + 1e-10 < self.station_power_kw
        ):
            raise ValueError("missing or inconsistent station power envelope")
        return peak


@dataclass(frozen=True, slots=True)
class ChargingSessionResult:
    status: ChargingStatus
    validity: ChargingValidity
    availability: ChargingAvailability
    feasibility: ChargingFeasibility
    completion: ChargingCompletion | None
    start: datetime | None
    end: datetime | None
    initial_soc: float
    final_soc: float
    target_soc: float
    requested_battery_energy_kwh: float
    battery_stored_energy_kwh: float
    unserved_battery_energy_kwh: float
    station_delivered_energy_kwh: float
    grid_energy_kwh: float
    charging_loss_kwh: float
    duration_s: float
    effective_power_trace: tuple[ChargingPowerInterval, ...]
    diagnostics: tuple[ChargingDiagnostic, ...]
    model_version: str
    curve_source: str | None = None
    curve_model_version: str | None = None
    assumptions: tuple[str, ...] = ()
    provenance: ChargingProvenance = ChargingProvenance()


@dataclass(frozen=True, slots=True)
class ChargingModelConfig:
    model_version: str = "charging-session-v1"
    soc_tolerance: float = 1e-12
    energy_tolerance_kwh: float = 1e-12
    power_tolerance_kw: float = 1e-10
    time_tolerance_s: float = 1e-9
