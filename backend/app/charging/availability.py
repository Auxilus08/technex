"""Deterministic connector occupancy and station-capacity validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from math import isfinite

from app.charging.types import ChargingMode, PowerBasis, TimeWindow


class CapacityStatus(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    UNAVAILABLE = "UNAVAILABLE"
    INFEASIBLE = "INFEASIBLE"
    FEASIBLE = "FEASIBLE"


# Stable audit identifier for the Phase 4.3 validation contract.
CAPACITY_VALIDATOR_MODEL_VERSION = "charging-capacity-v1"


class AvailabilityBlockCode(StrEnum):
    UNAVAILABLE = "UNAVAILABLE"
    MAINTENANCE = "MAINTENANCE"
    RESERVATION = "RESERVATION"


class CapacityDiagnosticCode(StrEnum):
    INVALID_POWER = "INVALID_POWER"
    INVALID_INTERVAL = "INVALID_INTERVAL"
    NAIVE_TIMESTAMP = "NAIVE_TIMESTAMP"
    DUPLICATE_SESSION_ID = "DUPLICATE_SESSION_ID"
    DUPLICATE_CONNECTOR_ID = "DUPLICATE_CONNECTOR_ID"
    DUPLICATE_VEHICLE_ID = "DUPLICATE_VEHICLE_ID"
    DUPLICATE_RESERVATION = "DUPLICATE_RESERVATION"
    CONNECTOR_CONFLICT = "CONNECTOR_CONFLICT"
    VEHICLE_CONFLICT = "VEHICLE_CONFLICT"
    CONNECTOR_UNAVAILABLE = "CONNECTOR_UNAVAILABLE"
    CONNECTOR_MAINTENANCE = "CONNECTOR_MAINTENANCE"
    CONNECTOR_RESERVED = "CONNECTOR_RESERVED"
    CONNECTOR_OUTSIDE_AVAILABILITY = "CONNECTOR_OUTSIDE_AVAILABILITY"
    INCOMPATIBLE_CONNECTOR = "INCOMPATIBLE_CONNECTOR"
    CONNECTOR_POWER_VIOLATION = "CONNECTOR_POWER_VIOLATION"
    VEHICLE_OUTSIDE_AVAILABILITY = "VEHICLE_OUTSIDE_AVAILABILITY"
    STATION_CLOSED = "STATION_CLOSED"
    STATION_POWER_VIOLATION = "STATION_POWER_VIOLATION"
    MISSING_STATION_CAPACITY = "MISSING_STATION_CAPACITY"
    INVALID_POWER_PROFILE = "INVALID_POWER_PROFILE"
    MISSING_POWER_PROFILE = "MISSING_POWER_PROFILE"
    STATION_MISMATCH = "STATION_MISMATCH"


@dataclass(frozen=True, slots=True)
class AvailabilityDiagnostic:
    code: CapacityDiagnosticCode
    detail: str
    session_ids: tuple[str, ...] = ()
    connector_id: str | None = None
    start: datetime | None = None
    end: datetime | None = None


@dataclass(frozen=True, slots=True)
class AvailabilityBlock:
    start: datetime
    end: datetime
    code: AvailabilityBlockCode
    reference_id: str = ""
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ConnectorAvailabilitySpec:
    connector_id: str
    station_id: str
    connector_type: str
    mode: ChargingMode
    status: str
    available_windows: tuple[TimeWindow, ...]
    blocks: tuple[AvailabilityBlock, ...] = ()
    rated_power_kw: float | None = None
    power_basis: PowerBasis | None = None


@dataclass(frozen=True, slots=True)
class VehicleAvailabilitySpec:
    vehicle_id: str
    available_windows: tuple[TimeWindow, ...]


@dataclass(frozen=True, slots=True)
class CapacityPowerInterval:
    """Constant station-side power over a half-open interval."""

    start: datetime
    end: datetime
    power_kw: float


@dataclass(frozen=True, slots=True)
class ProposedChargingSession:
    session_id: str
    vehicle_id: str
    station_id: str
    connector_id: str
    connector_type: str
    mode: ChargingMode
    start: datetime
    end: datetime
    power_basis: PowerBasis
    constant_power_kw: float | None = None
    power_profile: tuple[CapacityPowerInterval, ...] = ()


@dataclass(frozen=True, slots=True)
class StationCapacitySpec:
    station_id: str
    status: str
    operating_windows: tuple[TimeWindow, ...]
    maximum_power_kw: float | None
    power_basis: PowerBasis | None


@dataclass(frozen=True, slots=True)
class CapacityEvaluationInterval:
    start: datetime
    end: datetime
    active_session_ids: tuple[str, ...]
    aggregate_power_kw: float
    available_capacity_kw: float


@dataclass(frozen=True, slots=True)
class CapacityValidationResult:
    status: CapacityStatus
    feasible: bool
    connector_conflicts: tuple[AvailabilityDiagnostic, ...]
    availability_violations: tuple[AvailabilityDiagnostic, ...]
    power_violations: tuple[AvailabilityDiagnostic, ...]
    evaluated_intervals: tuple[CapacityEvaluationInterval, ...]
    diagnostics: tuple[AvailabilityDiagnostic, ...]
    model_version: str = CAPACITY_VALIDATOR_MODEL_VERSION


def _aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


def _valid_window(window: TimeWindow) -> bool:
    return _aware(window.start) and _aware(window.end) and window.start < window.end


def _valid_block(block: AvailabilityBlock) -> bool:
    return _aware(block.start) and _aware(block.end) and block.start < block.end


def _contains(intervals: tuple[TimeWindow, ...], start: datetime, end: datetime) -> bool:
    return any(window.start <= start and end <= window.end for window in intervals)


def _overlap(
    first_start: datetime, first_end: datetime, second_start: datetime, second_end: datetime
) -> tuple[datetime, datetime] | None:
    start = max(first_start, second_start)
    end = min(first_end, second_end)
    return (start, end) if start < end else None


def _session_power_segments(
    session: ProposedChargingSession,
) -> tuple[CapacityPowerInterval, ...] | None:
    if session.power_profile:
        return session.power_profile
    if session.constant_power_kw is None:
        return None
    return (CapacityPowerInterval(session.start, session.end, session.constant_power_kw),)


def _validate_session_power_profile(
    session: ProposedChargingSession,
) -> tuple[AvailabilityDiagnostic, ...]:
    segments = _session_power_segments(session)
    if segments is None:
        return (
            AvailabilityDiagnostic(
                CapacityDiagnosticCode.MISSING_POWER_PROFILE,
                "session must provide constant_power_kw or a power_profile",
                (session.session_id,),
            ),
        )
    diagnostics: list[AvailabilityDiagnostic] = []
    if any(not _aware(segment.start) or not _aware(segment.end) for segment in segments):
        return (
            AvailabilityDiagnostic(
                CapacityDiagnosticCode.NAIVE_TIMESTAMP,
                "power profile timestamps must be timezone-aware",
                (session.session_id,),
            ),
        )
    ordered = sorted(segments, key=lambda item: (item.start, item.end, item.power_kw))
    cursor = session.start
    for segment in ordered:
        if segment.start >= segment.end or not isfinite(segment.power_kw) or segment.power_kw < 0:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_POWER_PROFILE,
                    "power profile intervals require end after start and non-negative finite power",
                    (session.session_id,),
                    start=segment.start,
                    end=segment.end,
                )
            )
            continue
        if segment.start != cursor:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_POWER_PROFILE,
                    "power profile must cover the session contiguously without gaps or overlap",
                    (session.session_id,),
                    start=segment.start,
                    end=segment.end,
                )
            )
        cursor = segment.end
    if cursor != session.end:
        diagnostics.append(
            AvailabilityDiagnostic(
                CapacityDiagnosticCode.INVALID_POWER_PROFILE,
                "power profile must end at the proposed session end",
                (session.session_id,),
                start=session.start,
                end=session.end,
            )
        )
    return tuple(diagnostics)


def _profile_power_at(session: ProposedChargingSession, instant: datetime) -> float | None:
    segments = _session_power_segments(session)
    if segments is None:
        return None
    for segment in segments:
        if segment.start <= instant < segment.end:
            return segment.power_kw
    return None


def _diagnostic_sort_key(
    item: AvailabilityDiagnostic,
) -> tuple[str, str, tuple[str, ...], str, str]:
    return (
        item.code.value,
        item.connector_id or "",
        item.session_ids,
        item.start.isoformat() if item.start else "",
        item.end.isoformat() if item.end else "",
    )


def _result(
    status: CapacityStatus,
    connector_conflicts: list[AvailabilityDiagnostic],
    availability_violations: list[AvailabilityDiagnostic],
    power_violations: list[AvailabilityDiagnostic],
    evaluated_intervals: list[CapacityEvaluationInterval],
    diagnostics: list[AvailabilityDiagnostic],
) -> CapacityValidationResult:
    all_diagnostics = sorted(
        [*connector_conflicts, *availability_violations, *power_violations, *diagnostics],
        key=_diagnostic_sort_key,
    )
    return CapacityValidationResult(
        status=status,
        feasible=status is CapacityStatus.FEASIBLE,
        connector_conflicts=tuple(sorted(connector_conflicts, key=_diagnostic_sort_key)),
        availability_violations=tuple(sorted(availability_violations, key=_diagnostic_sort_key)),
        power_violations=tuple(sorted(power_violations, key=_diagnostic_sort_key)),
        evaluated_intervals=tuple(
            sorted(evaluated_intervals, key=lambda item: (item.start, item.end))
        ),
        diagnostics=tuple(all_diagnostics),
    )


def validate_station_capacity(
    station: StationCapacitySpec,
    connectors: tuple[ConnectorAvailabilitySpec, ...],
    vehicles: tuple[VehicleAvailabilitySpec, ...],
    sessions: tuple[ProposedChargingSession, ...],
    *,
    tolerance_kw: float = 1e-10,
) -> CapacityValidationResult:
    """Validate fixed proposed sessions without moving or prioritizing them."""
    connector_conflicts: list[AvailabilityDiagnostic] = []
    availability_violations: list[AvailabilityDiagnostic] = []
    power_violations: list[AvailabilityDiagnostic] = []
    diagnostics: list[AvailabilityDiagnostic] = []
    evaluated: list[CapacityEvaluationInterval] = []

    if not isfinite(tolerance_kw) or tolerance_kw < 0:
        diagnostics.append(
            AvailabilityDiagnostic(
                CapacityDiagnosticCode.INVALID_POWER,
                "tolerance_kw must be finite and non-negative",
            )
        )
        return _result(
            CapacityStatus.INVALID_INPUT,
            connector_conflicts,
            availability_violations,
            power_violations,
            evaluated,
            diagnostics,
        )
    if not station.station_id.strip() or station.status.lower() not in {"active", "available"}:
        availability_violations.append(
            AvailabilityDiagnostic(
                CapacityDiagnosticCode.STATION_CLOSED, "station is not available"
            )
        )
    if station.maximum_power_kw is None or station.power_basis is None:
        diagnostics.append(
            AvailabilityDiagnostic(
                CapacityDiagnosticCode.MISSING_STATION_CAPACITY,
                "station maximum power and power basis are required",
            )
        )
    elif not isfinite(station.maximum_power_kw) or station.maximum_power_kw < 0:
        diagnostics.append(
            AvailabilityDiagnostic(
                CapacityDiagnosticCode.INVALID_POWER_PROFILE,
                "station maximum power must be finite and non-negative",
            )
        )
    if any(not _valid_window(window) for window in station.operating_windows):
        diagnostics.append(
            AvailabilityDiagnostic(
                CapacityDiagnosticCode.INVALID_INTERVAL, "station operating windows are invalid"
            )
        )
    connector_map: dict[str, ConnectorAvailabilitySpec] = {}
    for connector in connectors:
        if connector.connector_id in connector_map:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.DUPLICATE_CONNECTOR_ID,
                    "connector identifiers must be unique",
                    connector_id=connector.connector_id,
                )
            )
        connector_map[connector.connector_id] = connector
        if connector.station_id != station.station_id:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.STATION_MISMATCH,
                    "connector belongs to another station",
                    connector_id=connector.connector_id,
                )
            )
        if connector.rated_power_kw is None or connector.power_basis is None:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_POWER,
                    "connector rated power and power basis are required",
                    connector_id=connector.connector_id,
                )
            )
        elif not isfinite(connector.rated_power_kw) or connector.rated_power_kw <= 0:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_POWER,
                    "connector rated power must be finite and positive",
                    connector_id=connector.connector_id,
                )
            )
        elif station.power_basis is not None and connector.power_basis is not station.power_basis:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_POWER,
                    "connector power basis must match station capacity basis",
                    connector_id=connector.connector_id,
                )
            )
        if any(not _valid_window(window) for window in connector.available_windows) or any(
            not _valid_block(block) for block in connector.blocks
        ):
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_INTERVAL,
                    "connector availability or block interval is invalid",
                    connector_id=connector.connector_id,
                )
            )
        seen_blocks: set[tuple[datetime, datetime, AvailabilityBlockCode, str]] = set()
        for block in connector.blocks:
            key = (block.start, block.end, block.code, block.reference_id)
            if key in seen_blocks and block.code is AvailabilityBlockCode.RESERVATION:
                diagnostics.append(
                    AvailabilityDiagnostic(
                        CapacityDiagnosticCode.DUPLICATE_RESERVATION,
                        "duplicate reservation interval",
                        connector_id=connector.connector_id,
                        start=block.start,
                        end=block.end,
                    )
                )
            seen_blocks.add(key)
    vehicle_map: dict[str, VehicleAvailabilitySpec] = {}
    for vehicle in vehicles:
        if vehicle.vehicle_id in vehicle_map:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.DUPLICATE_VEHICLE_ID,
                    "vehicle identifiers must be unique",
                    (vehicle.vehicle_id,),
                )
            )
        vehicle_map[vehicle.vehicle_id] = vehicle
        if any(not _valid_window(window) for window in vehicle.available_windows):
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_INTERVAL,
                    "vehicle availability interval is invalid",
                    (vehicle.vehicle_id,),
                )
            )
    session_map: dict[str, ProposedChargingSession] = {}
    for session in sessions:
        if session.session_id in session_map:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.DUPLICATE_SESSION_ID,
                    "session identifiers must be unique",
                    (session.session_id,),
                )
            )
        session_map[session.session_id] = session
        if not all(_aware(value) for value in (session.start, session.end)):
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.NAIVE_TIMESTAMP,
                    "session timestamps must be timezone-aware",
                    (session.session_id,),
                )
            )
        elif session.start >= session.end:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_INTERVAL,
                    "session end must be after session start",
                    (session.session_id,),
                )
            )
        if session.station_id != station.station_id:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.STATION_MISMATCH,
                    "session belongs to another station",
                    (session.session_id,),
                )
            )
        if session.power_basis is not station.power_basis:
            diagnostics.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INVALID_POWER_PROFILE,
                    "session power basis must match station capacity basis",
                    (session.session_id,),
                )
            )
        diagnostics.extend(_validate_session_power_profile(session))

    if diagnostics:
        return _result(
            CapacityStatus.INVALID_INPUT,
            connector_conflicts,
            availability_violations,
            power_violations,
            evaluated,
            diagnostics,
        )

    for session in sorted(sessions, key=lambda item: item.session_id):
        connector_for_session = connector_map.get(session.connector_id)
        vehicle_for_session = vehicle_map.get(session.vehicle_id)
        if connector_for_session is None:
            availability_violations.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.CONNECTOR_UNAVAILABLE,
                    "connector is not in snapshot",
                    (session.session_id,),
                    session.connector_id,
                    session.start,
                    session.end,
                )
            )
            continue
        if connector_for_session.status.lower() not in {"active", "available"}:
            availability_violations.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.CONNECTOR_UNAVAILABLE,
                    "connector is unavailable",
                    (session.session_id,),
                    connector_for_session.connector_id,
                    session.start,
                    session.end,
                )
            )
        if (
            connector_for_session.connector_type != session.connector_type
            or connector_for_session.mode is not session.mode
        ):
            connector_conflicts.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.INCOMPATIBLE_CONNECTOR,
                    "session connector requirements do not match physical connector",
                    (session.session_id,),
                    connector_for_session.connector_id,
                    session.start,
                    session.end,
                )
            )
        segments = _session_power_segments(session)
        if connector_for_session.rated_power_kw is not None and segments is not None:
            for segment in segments:
                if segment.power_kw > connector_for_session.rated_power_kw + tolerance_kw:
                    connector_conflicts.append(
                        AvailabilityDiagnostic(
                            CapacityDiagnosticCode.CONNECTOR_POWER_VIOLATION,
                            "session power exceeds connector rated power",
                            (session.session_id,),
                            connector_for_session.connector_id,
                            segment.start,
                            segment.end,
                        )
                    )
        if not _contains(connector_for_session.available_windows, session.start, session.end):
            availability_violations.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.CONNECTOR_OUTSIDE_AVAILABILITY,
                    "session is outside connector availability",
                    (session.session_id,),
                    connector_for_session.connector_id,
                    session.start,
                    session.end,
                )
            )
        if not _contains(station.operating_windows, session.start, session.end):
            availability_violations.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.STATION_CLOSED,
                    "session is outside station operating windows",
                    (session.session_id,),
                    connector_for_session.connector_id,
                    session.start,
                    session.end,
                )
            )
        if vehicle_for_session is None or not _contains(
            vehicle_for_session.available_windows, session.start, session.end
        ):
            availability_violations.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.VEHICLE_OUTSIDE_AVAILABILITY,
                    "session is outside vehicle availability",
                    (session.session_id,),
                    connector_for_session.connector_id,
                    session.start,
                    session.end,
                )
            )
        for block in connector_for_session.blocks:
            overlap = _overlap(session.start, session.end, block.start, block.end)
            if overlap is None:
                continue
            code = {
                AvailabilityBlockCode.MAINTENANCE: CapacityDiagnosticCode.CONNECTOR_MAINTENANCE,
                AvailabilityBlockCode.RESERVATION: CapacityDiagnosticCode.CONNECTOR_RESERVED,
                AvailabilityBlockCode.UNAVAILABLE: CapacityDiagnosticCode.CONNECTOR_UNAVAILABLE,
            }[block.code]
            availability_violations.append(
                AvailabilityDiagnostic(
                    code,
                    block.detail or block.code.value,
                    (session.session_id,),
                    connector_for_session.connector_id,
                    overlap[0],
                    overlap[1],
                )
            )

    ordered_sessions = sorted(sessions, key=lambda item: item.session_id)
    for index, first in enumerate(ordered_sessions):
        for second in ordered_sessions[index + 1 :]:
            overlap = _overlap(first.start, first.end, second.start, second.end)
            if overlap is None:
                continue
            if first.connector_id == second.connector_id:
                connector_conflicts.append(
                    AvailabilityDiagnostic(
                        CapacityDiagnosticCode.CONNECTOR_CONFLICT,
                        "connector sessions overlap",
                        (first.session_id, second.session_id),
                        first.connector_id,
                        overlap[0],
                        overlap[1],
                    )
                )
            if first.vehicle_id == second.vehicle_id:
                connector_conflicts.append(
                    AvailabilityDiagnostic(
                        CapacityDiagnosticCode.VEHICLE_CONFLICT,
                        "vehicle sessions overlap",
                        (first.session_id, second.session_id),
                        first.connector_id,
                        overlap[0],
                        overlap[1],
                    )
                )

    event_times = sorted(
        {time for session in sessions for time in (session.start, session.end)}
        | {
            time
            for session in sessions
            for segment in (_session_power_segments(session) or ())
            for time in (segment.start, segment.end)
        }
    )
    capacity_kw = station.maximum_power_kw or 0.0
    for start, end in zip(event_times, event_times[1:], strict=False):
        if start >= end:
            continue
        midpoint = start + (end - start) / 2
        active: list[str] = []
        aggregate = 0.0
        for session in ordered_sessions:
            if session.start <= midpoint < session.end:
                power = _profile_power_at(session, midpoint)
                if power is not None:
                    active.append(session.session_id)
                    aggregate += power
        if not active:
            continue
        evaluation = CapacityEvaluationInterval(
            start, end, tuple(sorted(active)), aggregate, capacity_kw
        )
        evaluated.append(evaluation)
        if aggregate > capacity_kw + tolerance_kw:
            power_violations.append(
                AvailabilityDiagnostic(
                    CapacityDiagnosticCode.STATION_POWER_VIOLATION,
                    "aggregate station power exceeds capacity",
                    tuple(sorted(active)),
                    start=start,
                    end=end,
                )
            )

    if diagnostics:
        status = CapacityStatus.INVALID_INPUT
    elif availability_violations:
        status = CapacityStatus.UNAVAILABLE
    elif connector_conflicts or power_violations:
        status = CapacityStatus.INFEASIBLE
    else:
        status = CapacityStatus.FEASIBLE
    return _result(
        status,
        connector_conflicts,
        availability_violations,
        power_violations,
        evaluated,
        diagnostics,
    )
