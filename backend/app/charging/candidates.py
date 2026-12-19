"""Deterministic simulator-backed charging candidate-pattern generation.

This module deliberately stops before optimization.  It enumerates bounded,
physically simulated alternatives and emits immutable patterns for a future
CP-SAT model to select.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from math import isfinite

from app.charging.availability import (
    CapacityDiagnosticCode,
    CapacityPowerInterval,
    CapacityStatus,
    ConnectorAvailabilitySpec,
    ProposedChargingSession,
    StationCapacitySpec,
    VehicleAvailabilitySpec,
    validate_station_capacity,
)
from app.charging.model import simulate_charging_session_safe
from app.charging.types import (
    ChargingCompletion,
    ChargingDiagnosticCode,
    ChargingMode,
    ChargingModelConfig,
    ChargingPowerInterval,
    ChargingProvenance,
    ChargingSessionRequest,
    ChargingSessionResult,
    ChargingStationSpec,
    ChargingStatus,
    ChargingVehicleLimits,
    PowerBasis,
    TimeWindow,
)

CANDIDATE_POLICY_VERSION = "charging-candidate-policy-v2"
SCHEDULER_GRID_VERSION = "charging-scheduler-grid-v1"
SCHEDULER_MODEL_VERSION = "charging-scheduler-v1"


class CandidateGenerationStatus(StrEnum):
    GENERATED = "GENERATED"
    NO_CANDIDATES = "NO_CANDIDATES"
    INVALID_INPUT = "INVALID_INPUT"
    UNAVAILABLE = "UNAVAILABLE"
    LIMIT_REACHED = "LIMIT_REACHED"
    FAILED = "FAILED"


class CandidateRouteStatus(StrEnum):
    FEASIBLE = "FEASIBLE"
    UNRESOLVED = "UNRESOLVED"
    UNAVAILABLE = "UNAVAILABLE"
    INFEASIBLE = "INFEASIBLE"


class CandidateRejectionClass(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    UNAVAILABLE = "UNAVAILABLE"
    INFEASIBLE = "INFEASIBLE"
    FAILED = "FAILED"
    LIMIT_REACHED = "LIMIT_REACHED"


class CandidateRejectionCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    INVALID_PROVENANCE = "INVALID_PROVENANCE"
    INVALID_HORIZON = "INVALID_HORIZON"
    INVALID_OPPORTUNITY = "INVALID_OPPORTUNITY"
    DUPLICATE_IDENTIFIER = "DUPLICATE_IDENTIFIER"
    NAIVE_TIMESTAMP = "NAIVE_TIMESTAMP"
    NON_UTC_TIMESTAMP = "NON_UTC_TIMESTAMP"
    GRID_MISCONFIGURED = "GRID_MISCONFIGURED"
    INCOMPATIBLE_CONNECTOR = "INCOMPATIBLE_CONNECTOR"
    CONNECTOR_UNAVAILABLE = "CONNECTOR_UNAVAILABLE"
    CONNECTOR_MAINTENANCE = "CONNECTOR_MAINTENANCE"
    CONNECTOR_RESERVED = "CONNECTOR_RESERVED"
    VEHICLE_UNAVAILABLE = "VEHICLE_UNAVAILABLE"
    STATION_UNAVAILABLE = "STATION_UNAVAILABLE"
    HORIZON_VIOLATION = "HORIZON_VIOLATION"
    STATION_CAPACITY_CONFLICT = "STATION_CAPACITY_CONFLICT"
    CONNECTOR_POWER_INFEASIBLE = "CONNECTOR_POWER_INFEASIBLE"
    BATTERY_ACCEPTANCE_INFEASIBLE = "BATTERY_ACCEPTANCE_INFEASIBLE"
    SOC_INFEASIBLE = "SOC_INFEASIBLE"
    ROUTE_ENERGY_INFEASIBLE = "ROUTE_ENERGY_INFEASIBLE"
    ROUTE_FEASIBILITY_UNAVAILABLE = "ROUTE_FEASIBILITY_UNAVAILABLE"
    SIMULATOR_INVALID = "SIMULATOR_INVALID"
    SIMULATOR_UNAVAILABLE = "SIMULATOR_UNAVAILABLE"
    SIMULATOR_INFEASIBLE = "SIMULATOR_INFEASIBLE"
    SIMULATOR_FAILURE = "SIMULATOR_FAILURE"
    PARTIAL_NOT_PERMITTED = "PARTIAL_NOT_PERMITTED"
    CANDIDATE_POLICY_LIMIT = "CANDIDATE_POLICY_LIMIT"


@dataclass(frozen=True, slots=True)
class CandidateDiagnostic:
    code: CandidateRejectionCode
    classification: CandidateRejectionClass
    detail: str
    opportunity_id: str = ""
    connector_id: str = ""
    start: datetime | None = None
    end: datetime | None = None


@dataclass(frozen=True, slots=True)
class CandidateProvenance:
    """Explicit generation provenance; empty identifiers are not invented."""

    charging: ChargingProvenance
    availability_snapshot_id: str
    route_snapshot_id: str | None = None
    source: str = ""


@dataclass(frozen=True, slots=True)
class RouteFeasibilityEvidence:
    evidence_id: str
    opportunity_id: str
    status: CandidateRouteStatus
    detail: str
    energy_model_version: str = ""
    arrival_soc: float | None = None
    required_departure_soc: float | None = None
    first_deficit_interval: int | None = None


@dataclass(frozen=True, slots=True)
class ChargingOpportunity:
    opportunity_id: str
    window: TimeWindow
    target_soc: float
    minimum_soc_after_session: float | None = None
    mandatory: bool = True
    allow_partial: bool = False


@dataclass(frozen=True, slots=True)
class CandidateGenerationConfig:
    policy_version: str = CANDIDATE_POLICY_VERSION
    grid_version: str = SCHEDULER_GRID_VERSION
    slot_seconds: int = 900
    max_start_slots: int = 96
    max_candidates_per_opportunity: int = 32
    max_sessions_per_pattern: int = 2
    max_patterns_per_vehicle: int = 64
    include_empty_pattern: bool = False
    require_route_feasibility: bool = False
    include_partial_candidates: bool = True
    charging_model_config: ChargingModelConfig = ChargingModelConfig()


@dataclass(frozen=True, slots=True)
class CandidateGenerationRequest:
    vehicle: ChargingVehicleLimits
    station: ChargingStationSpec
    connectors: tuple[ConnectorAvailabilitySpec, ...]
    vehicle_availability: VehicleAvailabilitySpec
    station_capacity: StationCapacitySpec
    planning_horizon: TimeWindow
    opportunities: tuple[ChargingOpportunity, ...]
    provenance: CandidateProvenance
    route_evidence: tuple[RouteFeasibilityEvidence, ...] = ()
    existing_sessions: tuple[ProposedChargingSession, ...] = ()
    existing_vehicle_availability: tuple[VehicleAvailabilitySpec, ...] = ()
    config: CandidateGenerationConfig = CandidateGenerationConfig()


@dataclass(frozen=True, slots=True)
class ChargingCandidateSession:
    candidate_session_id: str
    vehicle_id: str
    opportunity_id: str
    station_id: str
    connector_id: str
    connector_type: str
    mode: ChargingMode
    power_basis: PowerBasis
    start: datetime
    end: datetime
    usable_capacity_kwh: float
    result: ChargingSessionResult
    route_status: CandidateRouteStatus
    provenance: CandidateProvenance
    opportunity: ChargingOpportunity | None = None

    def __post_init__(self) -> None:
        if not self.candidate_session_id.strip() or not self.vehicle_id.strip():
            raise ValueError("candidate session identifiers cannot be empty")
        if not self.opportunity_id.strip() or not self.station_id.strip():
            raise ValueError("candidate session scope identifiers cannot be empty")
        if not self.connector_id.strip() or not self.connector_type.strip():
            raise ValueError("candidate connector identifiers cannot be empty")
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValueError("candidate session timestamps must be timezone-aware")
        if self.start > self.end:
            raise ValueError("candidate session end cannot precede start")
        if not isfinite(self.usable_capacity_kwh) or self.usable_capacity_kwh <= 0:
            raise ValueError("candidate usable capacity must be positive and finite")
        if self.result.start != self.start or self.result.end != self.end:
            raise ValueError("candidate interval must match simulator result")
        if self.result.status not in {ChargingStatus.COMPLETE, ChargingStatus.PARTIAL}:
            raise ValueError("candidate session must retain a complete or partial result")
        if self.result.completion not in {
            ChargingCompletion.COMPLETE,
            ChargingCompletion.PARTIAL,
        }:
            raise ValueError("candidate completion must match a charge result")
        if self.start == self.end:
            if (
                self.result.requested_battery_energy_kwh != 0.0
                or self.result.battery_stored_energy_kwh != 0.0
                or self.result.unserved_battery_energy_kwh != 0.0
                or self.result.effective_power_trace
            ):
                raise ValueError("zero-duration candidates must be zero-energy and trace-free")
        elif not self.result.effective_power_trace:
            raise ValueError("positive-duration candidates require a simulator power trace")
        previous_end = self.start
        previous_soc = self.result.initial_soc
        battery_trace_energy = 0.0
        station_trace_energy = 0.0
        if not all(
            isfinite(value)
            for value in (
                self.result.initial_soc,
                self.result.final_soc,
                self.result.requested_battery_energy_kwh,
                self.result.battery_stored_energy_kwh,
                self.result.unserved_battery_energy_kwh,
                self.result.station_delivered_energy_kwh,
                self.result.grid_energy_kwh,
                self.result.charging_loss_kwh,
                self.result.duration_s,
            )
        ):
            raise ValueError("candidate simulator result contains non-finite values")
        if (
            self.result.initial_soc < -1e-12
            or self.result.initial_soc > 1.0 + 1e-12
            or self.result.final_soc < -1e-12
            or self.result.final_soc > 1.0 + 1e-12
        ):
            raise ValueError("candidate SOC must remain in [0, 1]")
        if abs(self.result.duration_s - (self.end - self.start).total_seconds()) > 1e-9:
            raise ValueError("candidate duration does not match its interval")
        for interval in self.result.effective_power_trace:
            if (
                not _aware(interval.start)
                or not _aware(interval.end)
                or interval.start != previous_end
                or interval.start >= interval.end
                or interval.end > self.end
                or not all(
                    isfinite(value)
                    for value in (
                        interval.soc_before,
                        interval.soc_after,
                        interval.battery_power_kw,
                        interval.station_power_kw,
                        interval.battery_stored_energy_kwh,
                        interval.station_delivered_energy_kwh,
                    )
                )
                or interval.battery_power_kw < 0.0
                or interval.station_power_kw < 0.0
                or interval.soc_before < -1e-12
                or interval.soc_before > 1.0 + 1e-12
                or interval.soc_after < -1e-12
                or interval.soc_after > 1.0 + 1e-12
                or abs(interval.soc_before - previous_soc) > 1e-8
            ):
                raise ValueError("candidate simulator trace is invalid or non-contiguous")
            duration_s = (interval.end - interval.start).total_seconds()
            battery_trace_energy += interval.battery_power_kw * duration_s / 3600.0
            station_trace_energy += interval.station_power_kw * duration_s / 3600.0
            if (
                abs(
                    interval.battery_stored_energy_kwh
                    - interval.battery_power_kw * duration_s / 3600.0
                )
                > 1e-7
                or abs(
                    interval.station_delivered_energy_kwh
                    - interval.station_power_kw * duration_s / 3600.0
                )
                > 1e-7
            ):
                raise ValueError("candidate trace interval energy does not reconcile")
            previous_end = interval.end
            previous_soc = interval.soc_after
        if self.result.effective_power_trace and previous_end != self.end:
            raise ValueError("candidate simulator trace does not end at the result end")
        if self.result.effective_power_trace and (
            abs(battery_trace_energy - self.result.battery_stored_energy_kwh) > 1e-7
            or abs(station_trace_energy - self.result.station_delivered_energy_kwh) > 1e-7
        ):
            raise ValueError("candidate simulator trace energy does not reconcile")
        if self.result.effective_power_trace and abs(previous_soc - self.result.final_soc) > 1e-8:
            raise ValueError("candidate trace SOC does not reach reported final SOC")
        if (
            abs(
                self.result.requested_battery_energy_kwh
                - self.result.battery_stored_energy_kwh
                - self.result.unserved_battery_energy_kwh
            )
            > 1e-9
        ):
            raise ValueError("candidate battery energy accounting does not reconcile")
        if (
            abs(
                self.result.station_delivered_energy_kwh
                - self.result.battery_stored_energy_kwh
                - self.result.charging_loss_kwh
            )
            > 1e-9
        ):
            raise ValueError("candidate station energy accounting does not reconcile")
        if abs(self.result.grid_energy_kwh - self.result.station_delivered_energy_kwh) > 1e-7:
            raise ValueError("candidate grid and station energy do not reconcile")
        expected_soc = self.result.initial_soc + (
            self.result.battery_stored_energy_kwh / self.usable_capacity_kwh
        )
        if abs(expected_soc - self.result.final_soc) > 1e-8:
            raise ValueError("candidate SOC and stored energy do not reconcile")

    @property
    def duration_s(self) -> float:
        return self.result.duration_s

    @property
    def initial_soc(self) -> float:
        return self.result.initial_soc

    @property
    def final_soc(self) -> float:
        return self.result.final_soc

    @property
    def requested_battery_energy_kwh(self) -> float:
        return self.result.requested_battery_energy_kwh

    @property
    def stored_battery_energy_kwh(self) -> float:
        return self.result.battery_stored_energy_kwh

    @property
    def unserved_battery_energy_kwh(self) -> float:
        return self.result.unserved_battery_energy_kwh

    @property
    def station_delivered_energy_kwh(self) -> float:
        return self.result.station_delivered_energy_kwh

    @property
    def grid_energy_kwh(self) -> float:
        return self.result.grid_energy_kwh

    @property
    def charging_loss_kwh(self) -> float:
        return self.result.charging_loss_kwh

    @property
    def power_trace(self) -> tuple[ChargingPowerInterval, ...]:
        return self.result.effective_power_trace


@dataclass(frozen=True, slots=True)
class ChargingCandidatePattern:
    pattern_id: str
    vehicle_id: str
    sessions: tuple[ChargingCandidateSession, ...]
    served_opportunity_ids: tuple[str, ...]
    route_status: CandidateRouteStatus
    provenance: CandidateProvenance

    def __post_init__(self) -> None:
        if not self.pattern_id.strip() or not self.vehicle_id.strip():
            raise ValueError("pattern identifiers cannot be empty")
        if tuple(sorted(self.served_opportunity_ids)) != self.served_opportunity_ids:
            raise ValueError("served opportunity identifiers must be sorted")
        if len(set(self.served_opportunity_ids)) != len(self.served_opportunity_ids):
            raise ValueError("served opportunity identifiers must be unique")
        previous_end: datetime | None = None
        seen_sessions: set[str] = set()
        seen_opportunities: set[str] = set()
        expected_soc: float | None = None
        for session in self.sessions:
            if session.vehicle_id != self.vehicle_id:
                raise ValueError("all pattern sessions must use the same vehicle")
            if session.candidate_session_id in seen_sessions:
                raise ValueError("pattern session identifiers must be unique")
            if session.opportunity_id in seen_opportunities:
                raise ValueError("a pattern cannot serve one opportunity twice")
            if previous_end is not None and session.start < previous_end:
                raise ValueError("pattern sessions must be temporally ordered and non-overlapping")
            if expected_soc is not None and abs(session.initial_soc - expected_soc) > 1e-8:
                raise ValueError("pattern SOC transitions do not reconcile")
            seen_sessions.add(session.candidate_session_id)
            seen_opportunities.add(session.opportunity_id)
            previous_end = session.end
            expected_soc = session.final_soc
        if set(self.served_opportunity_ids) != seen_opportunities:
            raise ValueError("served opportunities must match pattern sessions")

    @property
    def session_count(self) -> int:
        return sum(session.start < session.end for session in self.sessions)

    @property
    def initial_soc(self) -> float | None:
        return self.sessions[0].initial_soc if self.sessions else None

    @property
    def final_soc(self) -> float | None:
        return self.sessions[-1].final_soc if self.sessions else None

    @property
    def stored_battery_energy_kwh(self) -> float:
        return sum(session.stored_battery_energy_kwh for session in self.sessions)

    @property
    def unserved_battery_energy_kwh(self) -> float:
        return sum(session.unserved_battery_energy_kwh for session in self.sessions)

    @property
    def station_delivered_energy_kwh(self) -> float:
        return sum(session.station_delivered_energy_kwh for session in self.sessions)

    @property
    def grid_energy_kwh(self) -> float:
        return sum(session.grid_energy_kwh for session in self.sessions)

    @property
    def charging_loss_kwh(self) -> float:
        return sum(session.charging_loss_kwh for session in self.sessions)


@dataclass(frozen=True, slots=True)
class CandidateGenerationResult:
    status: CandidateGenerationStatus
    patterns: tuple[ChargingCandidatePattern, ...]
    diagnostics: tuple[CandidateDiagnostic, ...]
    candidate_policy_version: str
    scheduling_grid_version: str
    counts_by_opportunity: tuple[tuple[str, int], ...] = ()
    limit_reached: bool = False


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _stable_id(prefix: str, value: object) -> str:
    digest = sha256(_canonical(value).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}-{digest}"


def _aware(value: datetime) -> bool:
    return (
        isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None
    )


def _utc(value: datetime) -> bool:
    return _aware(value) and value.utcoffset() == timedelta(0)


def _diagnostic(
    code: CandidateRejectionCode,
    classification: CandidateRejectionClass,
    detail: str,
    *,
    opportunity_id: str = "",
    connector_id: str = "",
    start: datetime | None = None,
    end: datetime | None = None,
) -> CandidateDiagnostic:
    return CandidateDiagnostic(
        code=code,
        classification=classification,
        detail=detail,
        opportunity_id=opportunity_id,
        connector_id=connector_id,
        start=start,
        end=end,
    )


def _diagnostic_sort_key(item: CandidateDiagnostic) -> tuple[str, str, str, str, str]:
    return (
        item.code.value,
        item.opportunity_id,
        item.connector_id,
        item.start.isoformat() if item.start else "",
        item.end.isoformat() if item.end else "",
    )


def _route_map(
    evidence: tuple[RouteFeasibilityEvidence, ...],
) -> tuple[dict[str, RouteFeasibilityEvidence], tuple[CandidateDiagnostic, ...]]:
    result: dict[str, RouteFeasibilityEvidence] = {}
    diagnostics: list[CandidateDiagnostic] = []
    for item in evidence:
        if not item.evidence_id.strip() or not item.opportunity_id.strip():
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.INVALID_REQUEST,
                    CandidateRejectionClass.INVALID_INPUT,
                    "route evidence identifiers cannot be empty",
                    opportunity_id=item.opportunity_id,
                )
            )
        elif item.opportunity_id in result:
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.DUPLICATE_IDENTIFIER,
                    CandidateRejectionClass.INVALID_INPUT,
                    "route evidence opportunity IDs must be unique",
                    opportunity_id=item.opportunity_id,
                )
            )
        result[item.opportunity_id] = item
    return result, tuple(diagnostics)


def _validate_request(
    request: CandidateGenerationRequest,
) -> tuple[CandidateDiagnostic, ...]:
    diagnostics: list[CandidateDiagnostic] = []
    config = request.config
    if not request.provenance.availability_snapshot_id.strip() or not (
        request.provenance.charging.snapshot_id.strip()
    ):
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.INVALID_PROVENANCE,
                CandidateRejectionClass.INVALID_INPUT,
                "charging and availability snapshot identifiers are required",
            )
        )
    horizon = request.planning_horizon
    if not _aware(horizon.start) or not _aware(horizon.end):
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.NAIVE_TIMESTAMP,
                CandidateRejectionClass.INVALID_INPUT,
                "planning horizon timestamps must be timezone-aware",
            )
        )
    elif not _utc(horizon.start) or not _utc(horizon.end):
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.NON_UTC_TIMESTAMP,
                CandidateRejectionClass.INVALID_INPUT,
                "planning horizon timestamps must be UTC",
            )
        )
    elif horizon.start >= horizon.end:
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.INVALID_HORIZON,
                CandidateRejectionClass.INVALID_INPUT,
                "planning horizon must have a positive duration",
            )
        )
    if (
        config.slot_seconds != 900
        or not config.grid_version.strip()
        or not config.policy_version.strip()
        or config.max_start_slots <= 0
        or config.max_candidates_per_opportunity <= 0
        or config.max_sessions_per_pattern <= 0
        or config.max_patterns_per_vehicle <= 0
    ):
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.GRID_MISCONFIGURED,
                CandidateRejectionClass.INVALID_INPUT,
                "candidate policy bounds and the 900-second grid are required",
            )
        )
    if request.vehicle.vehicle_id.strip() == "":
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.INVALID_REQUEST,
                CandidateRejectionClass.INVALID_INPUT,
                "vehicle ID cannot be empty",
            )
        )
    if request.station.station_id.strip() == "":
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.INVALID_REQUEST,
                CandidateRejectionClass.INVALID_INPUT,
                "station ID cannot be empty",
            )
        )
    if request.vehicle_availability.vehicle_id != request.vehicle.vehicle_id:
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.INVALID_REQUEST,
                CandidateRejectionClass.INVALID_INPUT,
                "vehicle availability does not match the vehicle",
            )
        )
    if request.station_capacity.station_id != request.station.station_id:
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.INVALID_REQUEST,
                CandidateRejectionClass.INVALID_INPUT,
                "station capacity does not match the station",
            )
        )
    for existing in request.existing_sessions:
        if not isinstance(existing.power_profile, tuple) or (
            existing.constant_power_kw is None
        ) != bool(existing.power_profile):
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.INVALID_REQUEST,
                    CandidateRejectionClass.INVALID_INPUT,
                    "fixed session requires exactly one immutable power representation",
                )
            )
            return tuple(diagnostics)
        powers = (
            (existing.constant_power_kw,)
            if existing.constant_power_kw is not None
            else tuple(piece.power_kw for piece in existing.power_profile)
        )
        if any(
            type(power) not in (int, float) or not isfinite(power) or power < 0 for power in powers
        ):
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.INVALID_REQUEST,
                    CandidateRejectionClass.INVALID_INPUT,
                    "invalid fixed session power",
                )
            )
    all_windows = (
        tuple(request.vehicle_availability.available_windows)
        + tuple(request.station.operating_windows)
        + tuple(window for item in request.connectors for window in item.available_windows)
        + tuple(item.window for item in request.opportunities)
        + tuple(request.station_capacity.operating_windows)
        + tuple(w for c in request.station.connectors for w in c.availability_windows)
        + tuple(TimeWindow(b.start, b.end) for c in request.connectors for b in c.blocks)
        + tuple(w for v in request.existing_vehicle_availability for w in v.available_windows)
        + tuple(TimeWindow(s.start, s.end) for s in request.existing_sessions)
        + tuple(
            TimeWindow(p.start, p.end) for s in request.existing_sessions for p in s.power_profile
        )
    )
    if any(not _aware(w.start) or not _aware(w.end) for w in all_windows):
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.NAIVE_TIMESTAMP,
                CandidateRejectionClass.INVALID_INPUT,
                "vehicle availability timestamps must be timezone-aware",
            )
        )
    elif any(not _utc(w.start) or not _utc(w.end) for w in all_windows):
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.NON_UTC_TIMESTAMP,
                CandidateRejectionClass.INVALID_INPUT,
                "candidate-generation windows must be UTC",
            )
        )
    elif any(w.start >= w.end for w in all_windows):
        diagnostics.append(
            _diagnostic(
                CandidateRejectionCode.INVALID_REQUEST,
                CandidateRejectionClass.INVALID_INPUT,
                "snapshot windows must have positive duration",
            )
        )
    connector_ids: set[str] = set()
    for connector in request.station.connectors:
        if connector.connector_id in connector_ids:
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.DUPLICATE_IDENTIFIER,
                    CandidateRejectionClass.INVALID_INPUT,
                    "station connector IDs must be unique",
                    connector_id=connector.connector_id,
                )
            )
        connector_ids.add(connector.connector_id)
    availability_ids: set[str] = set()
    for availability in request.connectors:
        if availability.connector_id in availability_ids:
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.DUPLICATE_IDENTIFIER,
                    CandidateRejectionClass.INVALID_INPUT,
                    "availability connector IDs must be unique",
                    connector_id=availability.connector_id,
                )
            )
        availability_ids.add(availability.connector_id)
        if availability.station_id != request.station.station_id:
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.INVALID_REQUEST,
                    CandidateRejectionClass.INVALID_INPUT,
                    "availability connector belongs to another station",
                    connector_id=availability.connector_id,
                )
            )
    seen_opportunities: set[str] = set()
    for opportunity in request.opportunities:
        if (
            not opportunity.opportunity_id.strip()
            or opportunity.opportunity_id in seen_opportunities
        ):
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.DUPLICATE_IDENTIFIER,
                    CandidateRejectionClass.INVALID_INPUT,
                    "opportunity IDs must be non-empty and unique",
                    opportunity_id=opportunity.opportunity_id,
                )
            )
        seen_opportunities.add(opportunity.opportunity_id)
        if (
            not _aware(opportunity.window.start)
            or not _aware(opportunity.window.end)
            or opportunity.window.start >= opportunity.window.end
            or not isfinite(opportunity.target_soc)
            or not 0.0 <= opportunity.target_soc <= 1.0
            or (
                opportunity.minimum_soc_after_session is not None
                and (
                    not isfinite(opportunity.minimum_soc_after_session)
                    or not 0.0 <= opportunity.minimum_soc_after_session <= 1.0
                )
            )
        ):
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.INVALID_OPPORTUNITY,
                    CandidateRejectionClass.INVALID_INPUT,
                    "opportunity window and SOC values are invalid",
                    opportunity_id=opportunity.opportunity_id,
                )
            )
    return tuple(sorted(diagnostics, key=_diagnostic_sort_key))


def _availability_rejection(
    code: CapacityDiagnosticCode,
) -> tuple[CandidateRejectionCode, CandidateRejectionClass]:
    if code is CapacityDiagnosticCode.CONNECTOR_MAINTENANCE:
        return CandidateRejectionCode.CONNECTOR_MAINTENANCE, CandidateRejectionClass.UNAVAILABLE
    if code is CapacityDiagnosticCode.CONNECTOR_RESERVED:
        return CandidateRejectionCode.CONNECTOR_RESERVED, CandidateRejectionClass.UNAVAILABLE
    if code in {
        CapacityDiagnosticCode.CONNECTOR_UNAVAILABLE,
        CapacityDiagnosticCode.CONNECTOR_OUTSIDE_AVAILABILITY,
    }:
        return CandidateRejectionCode.CONNECTOR_UNAVAILABLE, CandidateRejectionClass.UNAVAILABLE
    if code is CapacityDiagnosticCode.VEHICLE_OUTSIDE_AVAILABILITY:
        return CandidateRejectionCode.VEHICLE_UNAVAILABLE, CandidateRejectionClass.UNAVAILABLE
    if code is CapacityDiagnosticCode.STATION_CLOSED:
        return CandidateRejectionCode.STATION_UNAVAILABLE, CandidateRejectionClass.UNAVAILABLE
    if code in {
        CapacityDiagnosticCode.CONNECTOR_CONFLICT,
        CapacityDiagnosticCode.VEHICLE_CONFLICT,
        CapacityDiagnosticCode.STATION_POWER_VIOLATION,
        CapacityDiagnosticCode.CONNECTOR_POWER_VIOLATION,
    }:
        return CandidateRejectionCode.STATION_CAPACITY_CONFLICT, CandidateRejectionClass.INFEASIBLE
    return CandidateRejectionCode.INVALID_REQUEST, CandidateRejectionClass.INVALID_INPUT


def _simulator_rejection(
    result: ChargingSessionResult,
) -> CandidateDiagnostic:
    codes = {item.code for item in result.diagnostics}
    if result.status is ChargingStatus.INVALID_INPUT:
        classification = CandidateRejectionClass.INVALID_INPUT
        code = CandidateRejectionCode.SIMULATOR_INVALID
    elif result.status is ChargingStatus.UNAVAILABLE:
        classification = CandidateRejectionClass.UNAVAILABLE
        code = CandidateRejectionCode.SIMULATOR_UNAVAILABLE
    elif result.status is ChargingStatus.INFEASIBLE:
        classification = CandidateRejectionClass.INFEASIBLE
        code = CandidateRejectionCode.SIMULATOR_INFEASIBLE
    else:
        classification = CandidateRejectionClass.FAILED
        code = CandidateRejectionCode.SIMULATOR_FAILURE
    if ChargingDiagnosticCode.INCOMPATIBLE_CONNECTOR in codes:
        code = CandidateRejectionCode.INCOMPATIBLE_CONNECTOR
    elif ChargingDiagnosticCode.INSUFFICIENT_TIME in codes:
        code = CandidateRejectionCode.HORIZON_VIOLATION
    elif ChargingDiagnosticCode.INVALID_POWER in codes:
        code = CandidateRejectionCode.CONNECTOR_POWER_INFEASIBLE
    elif ChargingDiagnosticCode.BATTERY_LIMIT_REACHED in codes:
        code = CandidateRejectionCode.BATTERY_ACCEPTANCE_INFEASIBLE
    elif ChargingDiagnosticCode.INVALID_SOC in codes:
        code = CandidateRejectionCode.SOC_INFEASIBLE
    return _diagnostic(
        code,
        classification,
        "; ".join(item.detail for item in result.diagnostics)
        or f"charging simulator returned {result.status.value}",
    )


def _route_for_opportunity(
    opportunity: ChargingOpportunity,
    evidence: dict[str, RouteFeasibilityEvidence],
    require: bool,
) -> tuple[CandidateRouteStatus, CandidateDiagnostic | None]:
    item = evidence.get(opportunity.opportunity_id)
    if item is None:
        if require:
            return (
                CandidateRouteStatus.UNAVAILABLE,
                _diagnostic(
                    CandidateRejectionCode.ROUTE_FEASIBILITY_UNAVAILABLE,
                    CandidateRejectionClass.UNAVAILABLE,
                    "route feasibility evidence is required but unavailable",
                    opportunity_id=opportunity.opportunity_id,
                ),
            )
        return CandidateRouteStatus.UNRESOLVED, None
    if item.status is CandidateRouteStatus.INFEASIBLE:
        return (
            item.status,
            _diagnostic(
                CandidateRejectionCode.ROUTE_ENERGY_INFEASIBLE,
                CandidateRejectionClass.INFEASIBLE,
                item.detail,
                opportunity_id=opportunity.opportunity_id,
            ),
        )
    if item.status is CandidateRouteStatus.UNAVAILABLE and require:
        return (
            item.status,
            _diagnostic(
                CandidateRejectionCode.ROUTE_FEASIBILITY_UNAVAILABLE,
                CandidateRejectionClass.UNAVAILABLE,
                item.detail,
                opportunity_id=opportunity.opportunity_id,
            ),
        )
    return item.status, None


def _combine_route_status(
    current: CandidateRouteStatus, incoming: CandidateRouteStatus
) -> CandidateRouteStatus:
    if CandidateRouteStatus.INFEASIBLE in {current, incoming}:
        return CandidateRouteStatus.INFEASIBLE
    if CandidateRouteStatus.UNAVAILABLE in {current, incoming}:
        return CandidateRouteStatus.UNAVAILABLE
    if CandidateRouteStatus.UNRESOLVED in {current, incoming}:
        return CandidateRouteStatus.UNRESOLVED
    return CandidateRouteStatus.FEASIBLE


def _to_proposed_session(session: ChargingCandidateSession) -> ProposedChargingSession | None:
    if session.start == session.end:
        return None
    trace = session.power_trace
    profile = tuple(
        CapacityPowerInterval(interval.start, interval.end, interval.capacity_power_kw())
        for interval in trace
    )
    return ProposedChargingSession(
        session_id=session.candidate_session_id,
        vehicle_id=session.vehicle_id,
        station_id=session.station_id,
        connector_id=session.connector_id,
        connector_type=session.connector_type,
        mode=session.mode,
        start=session.start,
        end=session.end,
        power_basis=session.power_basis,
        constant_power_kw=(profile[0].power_kw if len(trace) == 1 else None),
        power_profile=() if len(trace) == 1 else profile,
    )


def _pattern_id(
    request: CandidateGenerationRequest,
    sessions: tuple[ChargingCandidateSession, ...],
    route_status: CandidateRouteStatus,
) -> str:
    return _stable_id(
        "pattern",
        {
            "vehicle": request.vehicle.vehicle_id,
            "initial_soc": request.vehicle.initial_soc,
            "usable_capacity_kwh": request.vehicle.usable_capacity_kwh,
            "charging_snapshot": request.provenance.charging.snapshot_id,
            "availability_snapshot": request.provenance.availability_snapshot_id,
            "route_snapshot": request.provenance.route_snapshot_id,
            "horizon": asdict(request.planning_horizon),
            "policy": request.config.policy_version,
            "grid": request.config.grid_version,
            "opportunities": [
                asdict(item)
                for item in sorted(request.opportunities, key=lambda item: item.opportunity_id)
            ],
            "sessions": [
                {
                    "id": item.candidate_session_id,
                    "signature": _candidate_signature(item),
                }
                for item in sessions
            ],
            "route_status": route_status.value,
        },
    )


def _session_id(
    vehicle_id: str,
    opportunity_id: str,
    station_id: str,
    connector_id: str,
    connector_type: str,
    mode: ChargingMode,
    power_basis: PowerBasis,
    start: datetime,
    target_soc: float,
    initial_soc: float,
    policy_version: str,
    grid_version: str,
    simulator_model_version: str,
    curve_model_version: str | None,
    availability_snapshot_id: str,
) -> str:
    return _stable_id(
        "session",
        {
            "vehicle": vehicle_id,
            "opportunity": opportunity_id,
            "station": station_id,
            "connector": connector_id,
            "connector_type": connector_type,
            "mode": mode.value,
            "power_basis": power_basis.value,
            "start": start.isoformat(),
            "target_soc": target_soc,
            "initial_soc": initial_soc,
            "policy": policy_version,
            "grid": grid_version,
            "simulator_model": simulator_model_version,
            "curve_model": curve_model_version,
            "availability_snapshot": availability_snapshot_id,
        },
    )


def _candidate_signature(session: ChargingCandidateSession) -> str:
    return _canonical(
        {
            "vehicle": session.vehicle_id,
            "opportunity": session.opportunity_id,
            "station": session.station_id,
            "connector": session.connector_id,
            "connector_type": session.connector_type,
            "mode": session.mode.value,
            "power_basis": session.power_basis.value,
            "start": session.start.isoformat(),
            "end": session.end.isoformat(),
            "soc_before": session.initial_soc,
            "soc_after": session.final_soc,
            "requested_kwh": session.requested_battery_energy_kwh,
            "stored_kwh": session.stored_battery_energy_kwh,
            "unserved_kwh": session.unserved_battery_energy_kwh,
            "station_kwh": session.station_delivered_energy_kwh,
            "grid_kwh": session.result.grid_energy_kwh,
            "loss_kwh": session.result.charging_loss_kwh,
            "model_version": session.result.model_version,
            "curve_version": session.result.curve_model_version,
            "availability_snapshot": session.provenance.availability_snapshot_id,
            "trace": [
                (
                    interval.start.isoformat(),
                    interval.end.isoformat(),
                    interval.station_power_kw,
                    interval.station_peak_power_kw,
                    interval.battery_power_kw,
                )
                for interval in session.power_trace
            ],
        }
    )


def _result(
    status: CandidateGenerationStatus,
    patterns: list[ChargingCandidatePattern],
    diagnostics: list[CandidateDiagnostic],
    config: CandidateGenerationConfig,
    counts: dict[str, int],
    limit_reached: bool,
) -> CandidateGenerationResult:
    return CandidateGenerationResult(
        status=status,
        patterns=tuple(sorted(patterns, key=lambda item: item.pattern_id)),
        diagnostics=tuple(sorted(diagnostics, key=_diagnostic_sort_key)),
        candidate_policy_version=config.policy_version,
        scheduling_grid_version=config.grid_version,
        counts_by_opportunity=tuple(sorted(counts.items())),
        limit_reached=limit_reached,
    )


def generate_charging_candidate_patterns(
    request: CandidateGenerationRequest,
) -> CandidateGenerationResult:
    """Generate bounded, simulator-backed patterns without optimizing them."""
    config = request.config
    try:
        request_diagnostics = list(_validate_request(request))
        route_evidence, route_diagnostics = _route_map(request.route_evidence)
    except (TypeError, ValueError, AttributeError, OverflowError) as exc:
        return _result(
            CandidateGenerationStatus.INVALID_INPUT,
            [],
            [
                _diagnostic(
                    CandidateRejectionCode.INVALID_REQUEST,
                    CandidateRejectionClass.INVALID_INPUT,
                    str(exc),
                )
            ],
            config,
            {},
            False,
        )
    request_diagnostics.extend(route_diagnostics)
    if request_diagnostics:
        return _result(
            CandidateGenerationStatus.INVALID_INPUT,
            [],
            request_diagnostics,
            config,
            {},
            False,
        )

    connector_availability = {connector.connector_id: connector for connector in request.connectors}
    station_connectors = {
        connector.connector_id: connector for connector in request.station.connectors
    }
    opportunities = tuple(
        sorted(request.opportunities, key=lambda item: (item.window.start, item.opportunity_id))
    )
    diagnostics: list[CandidateDiagnostic] = []
    session_signatures: set[str] = set()
    accepted_by_opportunity: dict[str, int] = {}
    reported_opportunity_limits: set[str] = set()
    counts: dict[str, int] = {}
    limit_reached = False
    patterns: list[ChargingCandidatePattern] = []
    states: list[tuple[tuple[ChargingCandidateSession, ...], float, CandidateRouteStatus]] = [
        ((), request.vehicle.initial_soc, CandidateRouteStatus.FEASIBLE)
    ]

    for opportunity in opportunities:
        route_status, route_diagnostic = _route_for_opportunity(
            opportunity, route_evidence, config.require_route_feasibility
        )
        if route_diagnostic is not None:
            diagnostics.append(route_diagnostic)
            states = []
            break
        next_states: list[
            tuple[tuple[ChargingCandidateSession, ...], float, CandidateRouteStatus]
        ] = []
        for sessions, current_soc, current_route_status in states:
            # Skipping is permitted only for optional obligations or when the
            # caller explicitly asks for a best-effort candidate library.
            if not opportunity.mandatory:
                next_states.append((sessions, current_soc, current_route_status))
            if len(sessions) >= config.max_sessions_per_pattern:
                limit_reached = True
                continue
            horizon = request.planning_horizon
            for slot in range(config.max_start_slots):
                offset = timedelta(seconds=config.slot_seconds * slot)
                if offset >= horizon.end - horizon.start:
                    break
                start = horizon.start + offset
                if not opportunity.window.start <= start < opportunity.window.end:
                    continue
                latest_end = min(opportunity.window.end, request.planning_horizon.end)
                if latest_end <= start:
                    diagnostics.append(
                        _diagnostic(
                            CandidateRejectionCode.HORIZON_VIOLATION,
                            CandidateRejectionClass.INFEASIBLE,
                            "opportunity has no positive in-horizon session window",
                            opportunity_id=opportunity.opportunity_id,
                            start=start,
                            end=latest_end,
                        )
                    )
                    continue
                for connector_id in sorted(station_connectors):
                    if (
                        accepted_by_opportunity.get(opportunity.opportunity_id, 0)
                        >= config.max_candidates_per_opportunity
                    ):
                        limit_reached = True
                        if opportunity.opportunity_id not in reported_opportunity_limits:
                            diagnostics.append(
                                _diagnostic(
                                    CandidateRejectionCode.CANDIDATE_POLICY_LIMIT,
                                    CandidateRejectionClass.LIMIT_REACHED,
                                    "per-opportunity candidate limit reached",
                                    opportunity_id=opportunity.opportunity_id,
                                    connector_id=connector_id,
                                    start=start,
                                    end=latest_end,
                                )
                            )
                            reported_opportunity_limits.add(opportunity.opportunity_id)
                        break
                    connector = station_connectors[connector_id]
                    availability = connector_availability.get(connector_id)
                    if availability is None:
                        diagnostics.append(
                            _diagnostic(
                                CandidateRejectionCode.CONNECTOR_UNAVAILABLE,
                                CandidateRejectionClass.UNAVAILABLE,
                                "connector has no availability snapshot",
                                opportunity_id=opportunity.opportunity_id,
                                connector_id=connector_id,
                                start=start,
                                end=latest_end,
                            )
                        )
                        continue
                    if not (
                        connector.connector_type in request.vehicle.compatible_connector_types
                        and connector.mode in request.vehicle.supported_modes
                    ):
                        diagnostics.append(
                            _diagnostic(
                                CandidateRejectionCode.INCOMPATIBLE_CONNECTOR,
                                CandidateRejectionClass.INFEASIBLE,
                                "vehicle cannot use connector",
                                opportunity_id=opportunity.opportunity_id,
                                connector_id=connector_id,
                                start=start,
                                end=latest_end,
                            )
                        )
                        continue
                    containing_windows = tuple(
                        window
                        for window in availability.available_windows
                        if window.start <= start < window.end
                    )
                    if not containing_windows:
                        diagnostics.append(
                            _diagnostic(
                                CandidateRejectionCode.CONNECTOR_UNAVAILABLE,
                                CandidateRejectionClass.UNAVAILABLE,
                                "session is outside connector availability",
                                opportunity_id=opportunity.opportunity_id,
                                connector_id=connector_id,
                                start=start,
                                end=latest_end,
                            )
                        )
                        continue
                    connector_available_end = min(
                        latest_end, max(window.end for window in containing_windows)
                    )
                    if connector_available_end <= start:
                        continue
                    vehicle = replace(request.vehicle, initial_soc=current_soc)
                    session_request = ChargingSessionRequest(
                        vehicle=vehicle,
                        station=request.station,
                        connector_id=connector_id,
                        requested_start=start,
                        latest_end=connector_available_end,
                        target_soc=opportunity.target_soc,
                        minimum_soc_after_session=opportunity.minimum_soc_after_session,
                        session_id="",
                        provenance=request.provenance.charging,
                    )
                    result = simulate_charging_session_safe(
                        session_request, config.charging_model_config
                    )
                    if result.status not in {ChargingStatus.COMPLETE, ChargingStatus.PARTIAL}:
                        diagnostic = _simulator_rejection(result)
                        diagnostics.append(
                            replace(
                                diagnostic,
                                opportunity_id=opportunity.opportunity_id,
                                connector_id=connector_id,
                                start=start,
                                end=latest_end,
                            )
                        )
                        continue
                    if result.status is ChargingStatus.PARTIAL and not (
                        not opportunity.mandatory
                        and opportunity.allow_partial
                        and config.include_partial_candidates
                    ):
                        diagnostics.append(
                            _diagnostic(
                                CandidateRejectionCode.PARTIAL_NOT_PERMITTED,
                                CandidateRejectionClass.INFEASIBLE,
                                "partial simulator result is not permitted for this obligation",
                                opportunity_id=opportunity.opportunity_id,
                                connector_id=connector_id,
                                start=start,
                                end=result.end,
                            )
                        )
                        continue
                    if result.start is None or result.end is None:
                        diagnostics.append(
                            _diagnostic(
                                CandidateRejectionCode.SIMULATOR_FAILURE,
                                CandidateRejectionClass.FAILED,
                                "simulator result has no candidate interval",
                                opportunity_id=opportunity.opportunity_id,
                                connector_id=connector_id,
                            )
                        )
                        continue
                    candidate_session_id = _session_id(
                        request.vehicle.vehicle_id,
                        opportunity.opportunity_id,
                        request.station.station_id,
                        connector_id,
                        connector.connector_type,
                        connector.mode,
                        connector.power_basis,
                        result.start,
                        opportunity.target_soc,
                        current_soc,
                        config.policy_version,
                        config.grid_version,
                        result.model_version,
                        result.curve_model_version,
                        request.provenance.availability_snapshot_id,
                    )
                    try:
                        candidate_session = ChargingCandidateSession(
                            candidate_session_id=candidate_session_id,
                            vehicle_id=request.vehicle.vehicle_id,
                            opportunity_id=opportunity.opportunity_id,
                            station_id=request.station.station_id,
                            connector_id=connector_id,
                            connector_type=connector.connector_type,
                            mode=connector.mode,
                            power_basis=connector.power_basis,
                            start=result.start,
                            end=result.end,
                            usable_capacity_kwh=request.vehicle.usable_capacity_kwh,
                            result=result,
                            route_status=route_status,
                            provenance=request.provenance,
                            opportunity=opportunity,
                        )
                        proposed = _to_proposed_session(candidate_session)
                    except ValueError as exc:
                        diagnostics.append(
                            _diagnostic(
                                CandidateRejectionCode.SIMULATOR_FAILURE,
                                CandidateRejectionClass.FAILED,
                                str(exc),
                                opportunity_id=opportunity.opportunity_id,
                                connector_id=connector_id,
                            )
                        )
                        continue
                    proposed_sessions = tuple(
                        item
                        for prior in sessions
                        if (item := _to_proposed_session(prior)) is not None
                    )
                    if proposed is not None:
                        proposed_sessions += (proposed,)
                    capacity_result = validate_station_capacity(
                        request.station_capacity,
                        request.connectors,
                        (request.vehicle_availability, *request.existing_vehicle_availability),
                        request.existing_sessions + proposed_sessions,
                    )
                    if capacity_result.status is not CapacityStatus.FEASIBLE:
                        code, classification = _availability_rejection(
                            capacity_result.diagnostics[0].code
                            if capacity_result.diagnostics
                            else CapacityDiagnosticCode.STATION_POWER_VIOLATION
                        )
                        diagnostics.append(
                            _diagnostic(
                                code,
                                classification,
                                "; ".join(item.detail for item in capacity_result.diagnostics)
                                or "Phase 4.3 rejected candidate coexistence",
                                opportunity_id=opportunity.opportunity_id,
                                connector_id=connector_id,
                                start=result.start,
                                end=result.end,
                            )
                        )
                        continue
                    signature = _candidate_signature(candidate_session)
                    if signature in session_signatures:
                        continue
                    session_signatures.add(signature)
                    accepted_by_opportunity[opportunity.opportunity_id] = (
                        accepted_by_opportunity.get(opportunity.opportunity_id, 0) + 1
                    )
                    next_route_status = _combine_route_status(current_route_status, route_status)
                    next_states.append(
                        (sessions + (candidate_session,), result.final_soc, next_route_status)
                    )
            counts[opportunity.opportunity_id] = accepted_by_opportunity.get(
                opportunity.opportunity_id, 0
            )
        states = sorted(
            next_states,
            key=lambda item: tuple(session.candidate_session_id for session in item[0]),
        )
        if len(states) > config.max_patterns_per_vehicle:
            limit_reached = True
            states = states[: config.max_patterns_per_vehicle]
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.CANDIDATE_POLICY_LIMIT,
                    CandidateRejectionClass.LIMIT_REACHED,
                    "pattern limit reached; deterministic prefix retained",
                    opportunity_id=opportunity.opportunity_id,
                )
            )

    for sessions, _, route_status in states:
        if not sessions and not config.include_empty_pattern:
            continue
        served = tuple(sorted(session.opportunity_id for session in sessions))
        try:
            patterns.append(
                ChargingCandidatePattern(
                    pattern_id=_pattern_id(request, sessions, route_status),
                    vehicle_id=request.vehicle.vehicle_id,
                    sessions=sessions,
                    served_opportunity_ids=served,
                    route_status=route_status,
                    provenance=request.provenance,
                )
            )
        except ValueError as exc:
            diagnostics.append(
                _diagnostic(
                    CandidateRejectionCode.SIMULATOR_FAILURE,
                    CandidateRejectionClass.FAILED,
                    str(exc),
                )
            )

    if limit_reached:
        status = CandidateGenerationStatus.LIMIT_REACHED
    elif patterns:
        status = CandidateGenerationStatus.GENERATED
    elif any(item.classification is CandidateRejectionClass.UNAVAILABLE for item in diagnostics):
        status = CandidateGenerationStatus.UNAVAILABLE
    elif diagnostics:
        status = CandidateGenerationStatus.NO_CANDIDATES
    else:
        status = CandidateGenerationStatus.NO_CANDIDATES
    return _result(status, patterns, diagnostics, config, counts, limit_reached)


__all__ = [
    "CANDIDATE_POLICY_VERSION",
    "SCHEDULER_GRID_VERSION",
    "SCHEDULER_MODEL_VERSION",
    "CandidateDiagnostic",
    "CandidateGenerationConfig",
    "CandidateGenerationRequest",
    "CandidateGenerationResult",
    "CandidateGenerationStatus",
    "CandidateProvenance",
    "CandidateRejectionClass",
    "CandidateRejectionCode",
    "CandidateRouteStatus",
    "ChargingCandidatePattern",
    "ChargingCandidateSession",
    "ChargingOpportunity",
    "RouteFeasibilityEvidence",
    "generate_charging_candidate_patterns",
]
