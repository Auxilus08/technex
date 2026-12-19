"""CP-SAT selection of simulator-backed charging patterns.

This module owns discrete pattern selection only.  Charging physics remains in
``app.charging.model`` and candidate generation remains in ``candidates``.
When OR-Tools is unavailable, requests fail explicitly with
``SOLVER_UNAVAILABLE`` rather than falling back to a different optimizer.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from itertools import combinations
from math import isfinite
from time import monotonic
from typing import Any

from app.charging.availability import (
    CapacityPowerInterval,
    ConnectorAvailabilitySpec,
    ProposedChargingSession,
    StationCapacitySpec,
)
from app.charging.candidates import (
    ChargingCandidatePattern,
    ChargingCandidateSession,
    ChargingOpportunity,
)
from app.charging.types import (
    ChargingAvailability,
    ChargingCompletion,
    ChargingFeasibility,
    ChargingMode,
    ChargingStatus,
    ChargingValidity,
    PowerBasis,
    TimeWindow,
)

_ortools: Any
_cp_model: Any

try:  # The domain package remains importable in environments without OR-Tools.
    import ortools as _ortools
    from ortools.sat.python import cp_model as _cp_model
except (ImportError, OSError):  # pragma: no cover - exercised by environment gates.
    _ortools = None
    _cp_model = None

ortools: Any = _ortools
cp_model: Any = _cp_model


CHARGING_SELECTION_MODEL_VERSION = "charging-selection-v2"
POWER_SCALE_W_PER_KW = 1000
_MAX_INTEGER = 2**62 - 1


class SelectionStatus(StrEnum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    MODEL_INVALID = "MODEL_INVALID"
    UNKNOWN = "UNKNOWN"
    FAILED = "FAILED"
    INVALID_INPUT = "INVALID_INPUT"
    SOLVER_UNAVAILABLE = "SOLVER_UNAVAILABLE"


class OptimizationProfile(StrEnum):
    """Explicit objective policy; the demo profile makes no evidence claims."""

    DEMO_OPERATIONAL = "DEMO_OPERATIONAL"
    AUTHORIZED_ENERGY_OPTIMIZATION = "AUTHORIZED_ENERGY_OPTIMIZATION"


class SelectionDiagnosticCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    DUPLICATE_PATTERN_ID = "DUPLICATE_PATTERN_ID"
    INVALID_PATTERN = "INVALID_PATTERN"
    INVALID_TIMESTAMP = "INVALID_TIMESTAMP"
    HORIZON_VIOLATION = "HORIZON_VIOLATION"
    GRID_VIOLATION = "GRID_VIOLATION"
    MISSING_STATION_CAPACITY = "MISSING_STATION_CAPACITY"
    POWER_BASIS_MISMATCH = "POWER_BASIS_MISMATCH"
    POWER_NOT_FINITE = "POWER_NOT_FINITE"
    INTEGER_OVERFLOW = "INTEGER_OVERFLOW"
    FIXED_SESSION_CONFLICT = "FIXED_SESSION_CONFLICT"
    DUPLICATE_FIXED_SESSION_ID = "DUPLICATE_FIXED_SESSION_ID"
    INVALID_FIXED_SESSION = "INVALID_FIXED_SESSION"
    STATION_UNAVAILABLE = "STATION_UNAVAILABLE"
    OBLIGATION_OWNER = "OBLIGATION_OWNER"
    SOLVER_UNAVAILABLE = "SOLVER_UNAVAILABLE"
    SOLVER_MODEL_INVALID = "SOLVER_MODEL_INVALID"
    SOLVER_FAILURE = "SOLVER_FAILURE"


@dataclass(frozen=True, slots=True)
class SelectionDiagnostic:
    code: SelectionDiagnosticCode
    detail: str
    pattern_id: str = ""
    station_id: str = ""
    connector_id: str = ""


@dataclass(frozen=True, slots=True)
class SelectionSolverConfig:
    max_time_seconds: float = 30.0
    random_seed: int = 0
    num_search_workers: int = 1
    log_search_progress: bool = False


@dataclass(frozen=True, slots=True)
class ChargingSelectionRequest:
    patterns: tuple[ChargingCandidatePattern, ...]
    planning_horizon: TimeWindow
    station_capacities: tuple[StationCapacitySpec, ...] = ()
    fixed_sessions: tuple[ProposedChargingSession, ...] = ()
    mandatory_obligation_ids: tuple[str, ...] = ()
    obligation_owners: tuple[tuple[str, str], ...] = ()
    solver: SelectionSolverConfig = SelectionSolverConfig()
    model_version: str = CHARGING_SELECTION_MODEL_VERSION
    fixed_connectors: tuple[ConnectorAvailabilitySpec, ...] = ()
    required_vehicle_ids: tuple[str, ...] = ()
    profile: OptimizationProfile = OptimizationProfile.DEMO_OPERATIONAL


@dataclass(frozen=True, slots=True)
class ChargingSelectionResult:
    status: SelectionStatus
    selected_pattern_ids: tuple[str, ...]
    selected_patterns: tuple[ChargingCandidatePattern, ...]
    diagnostics: tuple[SelectionDiagnostic, ...]
    model_version: str
    solver_name: str
    solver_version: str
    wall_time_seconds: float
    objective_name: str = "feasibility"
    objective_value: float = 0.0
    best_bound: float = 0.0
    has_feasible_incumbent: bool = False
    profile: OptimizationProfile = OptimizationProfile.DEMO_OPERATIONAL
    excluded_objectives: tuple[str, ...] = ("G:grid_energy", "W:charging_delay")


def _diagnostic(
    code: SelectionDiagnosticCode,
    detail: str,
    *,
    pattern_id: str = "",
    station_id: str = "",
    connector_id: str = "",
) -> SelectionDiagnostic:
    return SelectionDiagnostic(code, detail, pattern_id, station_id, connector_id)


def _sorted_diagnostics(
    diagnostics: list[SelectionDiagnostic],
) -> tuple[SelectionDiagnostic, ...]:
    return tuple(
        sorted(
            diagnostics,
            key=lambda item: (
                item.code.value,
                item.pattern_id,
                item.station_id,
                item.connector_id,
                item.detail,
            ),
        )
    )


def _result(
    request: ChargingSelectionRequest,
    status: SelectionStatus,
    diagnostics: list[SelectionDiagnostic],
    *,
    selected: tuple[ChargingCandidatePattern, ...] = (),
    wall_time_seconds: float = 0.0,
    solver_name: str = "",
    solver_version: str = "",
    has_feasible_incumbent: bool = False,
    objective_value: float = 0.0,
    best_bound: float = 0.0,
) -> ChargingSelectionResult:
    ordered = tuple(sorted(selected, key=lambda item: item.pattern_id))
    valid_request = isinstance(request, ChargingSelectionRequest)
    profile = request.profile if valid_request else OptimizationProfile.DEMO_OPERATIONAL
    return ChargingSelectionResult(
        status=status,
        selected_pattern_ids=tuple(item.pattern_id for item in ordered),
        selected_patterns=ordered,
        diagnostics=_sorted_diagnostics(diagnostics),
        model_version=CHARGING_SELECTION_MODEL_VERSION,
        solver_name=solver_name,
        solver_version=solver_version,
        wall_time_seconds=wall_time_seconds,
        has_feasible_incumbent=has_feasible_incumbent,
        objective_name="positive_sessions_then_canonical"
        if valid_request and request.patterns
        else "none",
        objective_value=objective_value,
        best_bound=best_bound,
        profile=profile,
        excluded_objectives=(
            ("G:grid_energy", "W:charging_delay")
            if profile is OptimizationProfile.DEMO_OPERATIONAL
            else ()
        ),
    )


def _aware_utc(value: datetime) -> bool:
    return (
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() == timedelta(0)
    )


def _interval(start: datetime, end: datetime, *, allow_empty: bool = False) -> None:
    if (
        not _aware_utc(start)
        or not _aware_utc(end)
        or start > end
        or (start == end and not allow_empty)
    ):
        raise _Invalid(SelectionDiagnosticCode.INVALID_TIMESTAMP, "expected ordered UTC timestamps")


def _overlaps(
    left_start: datetime, left_end: datetime, right_start: datetime, right_end: datetime
) -> bool:
    return max(left_start, right_start) < min(left_end, right_end)


def _conflict(
    left: ChargingCandidateSession | ProposedChargingSession,
    right: ChargingCandidateSession | ProposedChargingSession,
) -> bool:
    return (
        left.vehicle_id == right.vehicle_id
        or (left.station_id, left.connector_id) == (right.station_id, right.connector_id)
    ) and _overlaps(left.start, left.end, right.start, right.end)


class _Invalid(ValueError):
    def __init__(self, code: SelectionDiagnosticCode, detail: str) -> None:
        super().__init__(detail)
        self.code = code


def _number(value: object) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)) or (
        isinstance(value, float) and isfinite(value)
    )


def _identifier(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _bounded(value: int) -> int:
    if not 0 <= value <= _MAX_INTEGER:
        raise OverflowError("power or aggregate exceeds CP-SAT safety bounds")
    return value


def _scale_power(value_kw: float | None, *, upper: bool) -> int:
    if value_kw is None or not _number(value_kw) or value_kw < 0:
        raise _Invalid(SelectionDiagnosticCode.POWER_NOT_FINITE, "expected finite nonnegative kW")
    # Decimal kW as supplied, without a binary multiply crossing a watt boundary.
    if value_kw > _MAX_INTEGER:
        raise OverflowError("power exceeds CP-SAT safety bounds")
    numerator, denominator = Decimal(str(value_kw)).as_integer_ratio()
    watts, remainder = divmod(numerator * POWER_SCALE_W_PER_KW, denominator)
    return _bounded(watts + int(upper and remainder != 0))


def _validate_config(request: ChargingSelectionRequest) -> None:
    if not isinstance(request, ChargingSelectionRequest) or any(
        not isinstance(items, tuple)
        for items in (
            request.patterns,
            request.station_capacities,
            request.fixed_sessions,
            request.fixed_connectors,
            request.mandatory_obligation_ids,
            request.obligation_owners,
            request.required_vehicle_ids,
        )
    ):
        raise _Invalid(
            SelectionDiagnosticCode.INVALID_REQUEST, "expected immutable request collections"
        )
    horizon = request.planning_horizon
    _interval(horizon.start, horizon.end)
    if horizon.end - horizon.start > timedelta(days=1):
        raise _Invalid(SelectionDiagnosticCode.HORIZON_VIOLATION, "horizon exceeds one day")
    config = request.solver
    if (
        request.model_version != CHARGING_SELECTION_MODEL_VERSION
        or not isinstance(config, SelectionSolverConfig)
        or not _number(config.max_time_seconds)
        or not isfinite(config.max_time_seconds)
        or config.max_time_seconds <= 0
        or type(config.random_seed) is not int
        or not 0 <= config.random_seed < 2**31
        or type(config.num_search_workers) is not int
        or config.num_search_workers != 1
        or type(config.log_search_progress) is not bool
    ):
        raise _Invalid(
            SelectionDiagnosticCode.INVALID_REQUEST, "invalid solver configuration or model version"
        )
    if request.profile is OptimizationProfile.AUTHORIZED_ENERGY_OPTIMIZATION:
        raise _Invalid(
            SelectionDiagnosticCode.INVALID_REQUEST,
            "authorized profile requires trusted registry, approval, evidence preflight, exact G reconstruction, and atomic solver binding",
        )


def _validate_stations(request: ChargingSelectionRequest) -> dict[str, StationCapacitySpec]:
    capacities: dict[str, StationCapacitySpec] = {}
    for station in request.station_capacities:
        if not _identifier(station.station_id) or station.station_id in capacities:
            raise _Invalid(
                SelectionDiagnosticCode.INVALID_REQUEST, "invalid or duplicate station ID"
            )
        _scale_power(station.maximum_power_kw, upper=False)
        if not isinstance(station.power_basis, PowerBasis):
            raise _Invalid(
                SelectionDiagnosticCode.POWER_BASIS_MISMATCH, "unknown station power basis"
            )
        if not isinstance(station.operating_windows, tuple):
            raise _Invalid(
                SelectionDiagnosticCode.INVALID_REQUEST, "station windows must be a tuple"
            )
        for window in station.operating_windows:
            _interval(window.start, window.end)
        horizon = request.planning_horizon
        if station.status.lower() not in {"active", "available"} or not any(
            window.start <= horizon.start and horizon.end <= window.end
            for window in station.operating_windows
        ):
            raise _Invalid(
                SelectionDiagnosticCode.STATION_UNAVAILABLE,
                f"station {station.station_id} unavailable for horizon",
            )
        capacities[station.station_id] = station
    return capacities


def _validate_scope(
    session: ProposedChargingSession | ChargingCandidateSession,
    horizon: TimeWindow,
    stations: dict[str, StationCapacitySpec],
) -> None:
    _interval(session.start, session.end, allow_empty=isinstance(session, ChargingCandidateSession))
    if session.start < horizon.start or session.end > horizon.end:
        raise _Invalid(
            SelectionDiagnosticCode.HORIZON_VIOLATION, "session outside planning horizon"
        )
    station = stations.get(session.station_id)
    if station is None:
        raise _Invalid(SelectionDiagnosticCode.MISSING_STATION_CAPACITY, "missing station capacity")
    if session.power_basis is not station.power_basis:
        raise _Invalid(
            SelectionDiagnosticCode.POWER_BASIS_MISMATCH, "session and station power bases differ"
        )


def _fixed_profile(session: ProposedChargingSession) -> tuple[CapacityPowerInterval, ...]:
    if not isinstance(session.power_profile, tuple):
        raise _Invalid(
            SelectionDiagnosticCode.INVALID_FIXED_SESSION, "fixed profile must be a tuple"
        )
    if session.constant_power_kw is not None and not session.power_profile:
        return (CapacityPowerInterval(session.start, session.end, session.constant_power_kw),)
    if session.constant_power_kw is None and session.power_profile:
        return session.power_profile
    raise _Invalid(
        SelectionDiagnosticCode.INVALID_FIXED_SESSION,
        "provide exactly one fixed power representation",
    )


def _connector_matches(
    session: ProposedChargingSession | ChargingCandidateSession,
    connector: ConnectorAvailabilitySpec,
) -> bool:
    return (
        session.connector_type == connector.connector_type
        and session.mode is connector.mode
        and connector.status.lower() in {"active", "available"}
        and any(
            w.start <= session.start and session.end <= w.end for w in connector.available_windows
        )
        and not any(_overlaps(session.start, session.end, b.start, b.end) for b in connector.blocks)
    )


def _validate_fixed(
    request: ChargingSelectionRequest, stations: dict[str, StationCapacitySpec]
) -> None:
    connectors: dict[tuple[str, str], ConnectorAvailabilitySpec] = {}
    invalid = SelectionDiagnosticCode.INVALID_FIXED_SESSION
    for connector in request.fixed_connectors:
        key = connector.station_id, connector.connector_id
        station = stations.get(connector.station_id)
        if (
            key in connectors
            or station is None
            or not isinstance(connector.available_windows, tuple)
            or not isinstance(connector.blocks, tuple)
            or not _identifier(connector.connector_id)
            or not _identifier(connector.connector_type)
            or not isinstance(connector.mode, ChargingMode)
            or connector.power_basis is not station.power_basis
            or not _number(connector.rated_power_kw)
            or not connector.rated_power_kw
            or connector.rated_power_kw <= 0
        ):
            raise _Invalid(invalid, "invalid or duplicate fixed connector snapshot")
        for window in connector.available_windows:
            _interval(window.start, window.end)
        for block in connector.blocks:
            _interval(block.start, block.end)
        connectors[key] = connector

    seen: set[str] = set()
    for session in request.fixed_sessions:
        if not _identifier(session.session_id) or session.session_id in seen:
            raise _Invalid(
                SelectionDiagnosticCode.DUPLICATE_FIXED_SESSION_ID,
                "fixed session IDs must be unique and non-empty",
            )
        seen.add(session.session_id)
        _validate_scope(session, request.planning_horizon, stations)
        profile = _fixed_profile(session)
        matched = connectors.get((session.station_id, session.connector_id))
        if (
            not _identifier(session.vehicle_id)
            or matched is None
            or matched.rated_power_kw is None
            or not _connector_matches(session, matched)
        ):
            raise _Invalid(invalid, f"missing or incompatible connector for {session.session_id}")
        cursor = session.start
        for segment in profile:
            _interval(segment.start, segment.end)
            _scale_power(segment.power_kw, upper=True)
            if segment.start != cursor or segment.power_kw > matched.rated_power_kw:
                raise _Invalid(invalid, "discontinuous or over-rated fixed profile")
            cursor = segment.end
        if cursor != session.end:
            raise _Invalid(invalid, "fixed profile must cover the session")
    for left, right in combinations(request.fixed_sessions, 2):
        if _conflict(left, right):
            raise _Invalid(
                SelectionDiagnosticCode.FIXED_SESSION_CONFLICT,
                f"fixed sessions {left.session_id} and {right.session_id} overlap",
            )


def _validate_candidate(
    session: ChargingCandidateSession,
    request: ChargingSelectionRequest,
    stations: dict[str, StationCapacitySpec],
) -> None:
    _validate_scope(session, request.planning_horizon, stations)
    invalid = SelectionDiagnosticCode.INVALID_PATTERN
    if session.start < session.end and (session.start - request.planning_horizon.start) % timedelta(
        minutes=15
    ):
        raise _Invalid(
            SelectionDiagnosticCode.GRID_VIOLATION, "positive-duration start is off grid"
        )
    result = session.result
    for stamp in (result.start, result.end):
        if stamp is None or not _aware_utc(stamp):
            raise _Invalid(SelectionDiagnosticCode.INVALID_TIMESTAMP, "invalid simulator timestamp")
    if not isinstance(session.power_trace, tuple):
        raise _Invalid(invalid, "candidate trace must be a tuple")
    for piece in session.power_trace:
        _interval(piece.start, piece.end)
        if not _number(piece.station_power_kw) or not _number(piece.battery_power_kw):
            raise _Invalid(invalid, "invalid trace power")
        _scale_power(piece.capacity_power_kw(), upper=True)

    source = session.opportunity
    if source is None or source.opportunity_id != session.opportunity_id:
        raise _Invalid(invalid, "missing or inconsistent source opportunity")
    _interval(source.window.start, source.window.end)
    if not (
        source.window.start <= session.start < source.window.end
        and session.end <= source.window.end
    ):
        raise _Invalid(invalid, "candidate outside opportunity window")
    if (
        type(source.mandatory) is not bool
        or type(source.allow_partial) is not bool
        or any(
            not _number(x) or not 0 <= x <= 1
            for x in (source.target_soc, result.target_soc, result.initial_soc, result.final_soc)
        )
        or (
            source.minimum_soc_after_session is not None
            and (
                not _number(source.minimum_soc_after_session)
                or not 0 <= source.minimum_soc_after_session <= 1
            )
        )
        or any(
            not _number(x) or x < 0
            for x in (
                session.usable_capacity_kwh,
                session.requested_battery_energy_kwh,
                session.stored_battery_energy_kwh,
                session.unserved_battery_energy_kwh,
            )
        )
    ):
        raise _Invalid(invalid, "invalid opportunity SOC or battery energy")
    target = max(source.target_soc, source.minimum_soc_after_session or 0.0)
    required = (target - result.initial_soc) * session.usable_capacity_kwh
    if (
        result.target_soc != target
        or required < 0
        or abs(required - session.requested_battery_energy_kwh) > 1e-9
        or result.validity is not ChargingValidity.VALID
        or result.availability is not ChargingAvailability.AVAILABLE
    ):
        raise _Invalid(invalid, "candidate contradicts source target or required energy")
    if result.status is ChargingStatus.COMPLETE:
        if (
            result.completion is not ChargingCompletion.COMPLETE
            or result.feasibility is not ChargingFeasibility.FEASIBLE
            or abs(result.final_soc - target) > 1e-12
            or abs(session.stored_battery_energy_kwh - required) > 1e-9
            or session.unserved_battery_energy_kwh > 1e-9
        ):
            raise _Invalid(invalid, "complete result fails SOC or stored energy requirement")
    elif (
        result.status is not ChargingStatus.PARTIAL
        or result.completion is not ChargingCompletion.PARTIAL
        or source.mandatory
        or not source.allow_partial
        or result.feasibility is not ChargingFeasibility.INFEASIBLE
        or session.unserved_battery_energy_kwh <= 0
    ):
        raise _Invalid(invalid, "invalid partial result")


def _validate_patterns(
    request: ChargingSelectionRequest,
    patterns: tuple[ChargingCandidatePattern, ...],
    stations: dict[str, StationCapacitySpec],
) -> set[str]:
    mandatory = set(request.mandatory_obligation_ids)
    if len(mandatory) != len(request.mandatory_obligation_ids) or not all(
        map(_identifier, mandatory)
    ):
        raise _Invalid(SelectionDiagnosticCode.INVALID_REQUEST, "invalid or duplicate mandatory ID")
    owners: dict[str, str] = {}
    for declaration in request.obligation_owners:
        if (
            not isinstance(declaration, tuple)
            or len(declaration) != 2
            or not all(map(_identifier, declaration))
            or declaration[0] in owners
        ):
            raise _Invalid(
                SelectionDiagnosticCode.OBLIGATION_OWNER, "invalid or duplicate owner declaration"
            )
        owners[declaration[0]] = declaration[1]
    if not mandatory.issubset(owners):
        raise _Invalid(
            SelectionDiagnosticCode.OBLIGATION_OWNER, "mandatory ID requires explicit owner"
        )

    sources: dict[str, ChargingOpportunity] = {}
    initial_states: dict[str, tuple[float, float]] = {}
    snapshots: dict[str, tuple[str, str, str | None]] = {}
    connectors = {(c.station_id, c.connector_id): c for c in request.fixed_connectors}
    seen: set[str] = set()
    for pattern in patterns:
        if not _identifier(pattern.pattern_id) or pattern.pattern_id in seen:
            raise _Invalid(
                SelectionDiagnosticCode.DUPLICATE_PATTERN_ID,
                "pattern IDs must be unique and non-empty",
            )
        seen.add(pattern.pattern_id)
        if not isinstance(pattern.sessions, tuple):
            raise _Invalid(
                SelectionDiagnosticCode.INVALID_PATTERN, "pattern sessions must be a tuple"
            )
        provenance = pattern.provenance
        snapshot = (
            provenance.charging.snapshot_id,
            provenance.availability_snapshot_id,
            provenance.route_snapshot_id,
        )
        if (
            not _identifier(snapshot[0])
            or not _identifier(snapshot[1])
            or snapshots.setdefault(pattern.vehicle_id, snapshot) != snapshot
        ):
            raise _Invalid(SelectionDiagnosticCode.INVALID_PATTERN, "inconsistent vehicle snapshot")
        if pattern.sessions:
            first = pattern.sessions[0]
            state = (first.initial_soc, first.usable_capacity_kwh)
            if initial_states.setdefault(pattern.vehicle_id, state) != state:
                raise _Invalid(
                    SelectionDiagnosticCode.INVALID_PATTERN,
                    "alternatives disagree on initial vehicle state",
                )
        for session in pattern.sessions:
            if session.provenance != provenance or session.result.provenance != provenance.charging:
                raise _Invalid(
                    SelectionDiagnosticCode.INVALID_PATTERN, "inconsistent session provenance"
                )
            _validate_candidate(session, request, stations)
            connector = connectors.get((session.station_id, session.connector_id))
            if (
                connector is not None
                and session.start < session.end
                and (
                    not _connector_matches(session, connector)
                    or connector.rated_power_kw is None
                    or any(
                        piece.capacity_power_kw() > connector.rated_power_kw
                        for piece in session.power_trace
                    )
                )
            ):
                raise _Invalid(
                    SelectionDiagnosticCode.INVALID_PATTERN,
                    "candidate contradicts connector snapshot",
                )
            source = session.opportunity
            assert source is not None  # checked by _validate_candidate
            oid = source.opportunity_id
            if owners.setdefault(oid, pattern.vehicle_id) != pattern.vehicle_id:
                raise _Invalid(
                    SelectionDiagnosticCode.OBLIGATION_OWNER, f"contradictory owner for {oid}"
                )
            if (
                sources.setdefault(oid, source) != source
                or initial_states[pattern.vehicle_id][1] != session.usable_capacity_kwh
            ):
                raise _Invalid(
                    SelectionDiagnosticCode.INVALID_PATTERN,
                    "inconsistent opportunity or battery snapshot",
                )
            if source.mandatory:
                mandatory.add(oid)
    return mandatory


# Each row bounds one elementary interval. Splitting at all trace events
# refines the 15-minute grid without duplicating identical rows across slots.
type _CapacityRow = tuple[dict[int, int], int]


def _capacity_rows(
    request: ChargingSelectionRequest, patterns: tuple[ChargingCandidatePattern, ...]
) -> list[_CapacityRow]:
    rows: list[_CapacityRow] = []
    for station in sorted(request.station_capacities, key=lambda s: s.station_id):
        limit = _scale_power(station.maximum_power_kw, upper=False)
        events: dict[datetime, list[tuple[int, int]]] = defaultdict(list)
        for fixed in request.fixed_sessions:
            if fixed.station_id == station.station_id:
                for segment in _fixed_profile(fixed):
                    watts = _scale_power(segment.power_kw, upper=True)
                    events[segment.start].append((-1, watts))
                    events[segment.end].append((-1, -watts))
        for index, pattern in enumerate(patterns):
            for session in pattern.sessions:
                if session.station_id == station.station_id:
                    for piece in session.power_trace:
                        watts = _scale_power(piece.capacity_power_kw(), upper=True)
                        events[piece.start].append((index, watts))
                        events[piece.end].append((index, -watts))
        active: dict[int, int] = {}
        fixed_w = 0
        for instant in sorted(events):
            # Apply all departures and arrivals together for [start, end).
            for index, delta in sorted(events[instant], key=lambda event: event[1]):
                if index == -1:
                    fixed_w = _bounded(fixed_w + delta)
                else:
                    power = _bounded(active.get(index, 0) + delta)
                    if power:
                        active[index] = power
                    else:
                        active.pop(index, None)
            # Python integers are unbounded. Prove bounds even with every
            # alternative active before handing any expression to CP-SAT.
            _bounded(fixed_w + sum(active.values()))
            if fixed_w > limit:
                raise _Invalid(
                    SelectionDiagnosticCode.FIXED_SESSION_CONFLICT,
                    f"fixed load exceeds capacity at {station.station_id} {instant.isoformat()}",
                )
            if active:
                rows.append((active.copy(), _bounded(limit - fixed_w)))
    return rows


def solve_charging_selection(request: ChargingSelectionRequest) -> ChargingSelectionResult:
    """Build and solve the deterministic hard-constraint pattern model."""
    try:
        _validate_config(request)
        stations = _validate_stations(request)
        _validate_fixed(request, stations)
        patterns = tuple(sorted(request.patterns, key=lambda item: item.pattern_id))
        _bounded(len(patterns))
        mandatory = _validate_patterns(request, patterns, stations)
        if not isinstance(request.profile, OptimizationProfile):
            raise _Invalid(SelectionDiagnosticCode.INVALID_REQUEST, "unknown objective profile")
        required = set(request.required_vehicle_ids)
        if len(required) != len(request.required_vehicle_ids) or not all(
            map(_identifier, required)
        ):
            raise _Invalid(
                SelectionDiagnosticCode.INVALID_REQUEST, "invalid required vehicle scope"
            )
        represented = {pattern.vehicle_id for pattern in patterns}
        if required and represented != required:
            raise _Invalid(
                SelectionDiagnosticCode.INVALID_PATTERN,
                "candidate library does not exactly cover required vehicle scope",
            )
        rows = _capacity_rows(request, patterns)
    except (ValueError, TypeError, AttributeError, ArithmeticError) as exc:
        code = SelectionDiagnosticCode.INVALID_REQUEST
        if isinstance(exc, _Invalid):
            code = exc.code
        elif isinstance(exc, OverflowError):
            code = SelectionDiagnosticCode.INTEGER_OVERFLOW
        return _result(request, SelectionStatus.INVALID_INPUT, [_diagnostic(code, str(exc))])
    if cp_model is None:
        return _result(
            request,
            SelectionStatus.SOLVER_UNAVAILABLE,
            [
                _diagnostic(
                    SelectionDiagnosticCode.SOLVER_UNAVAILABLE, "OR-Tools CP-SAT is not installed"
                )
            ],
        )

    started = monotonic()
    try:
        return _solve(request, patterns, mandatory, rows, started)
    except Exception as exc:
        return _result(
            request,
            SelectionStatus.FAILED,
            [_diagnostic(SelectionDiagnosticCode.SOLVER_FAILURE, str(exc))],
            wall_time_seconds=monotonic() - started,
            solver_name="CP-SAT",
            solver_version=str(getattr(ortools, "__version__", "unknown")),
        )


def _solve(
    request: ChargingSelectionRequest,
    patterns: tuple[ChargingCandidatePattern, ...],
    mandatory: set[str],
    rows: list[_CapacityRow],
    started: float,
) -> ChargingSelectionResult:
    model = cp_model.CpModel()
    variables = [
        model.NewBoolVar(f"select_{index}_{pattern.pattern_id}")
        for index, pattern in enumerate(patterns)
    ]
    by_vehicle: dict[str, list[int]] = {}
    for index, pattern in enumerate(patterns):
        by_vehicle.setdefault(pattern.vehicle_id, []).append(index)
    for indices in by_vehicle.values():
        model.Add(sum(variables[index] for index in indices) == 1)

    for obligation_id in sorted(mandatory):
        indices = [
            index
            for index, pattern in enumerate(patterns)
            if any(
                session.opportunity_id == obligation_id
                and session.result.status is ChargingStatus.COMPLETE
                for session in pattern.sessions
            )
        ]
        model.Add(sum(variables[index] for index in indices) == 1)

    for left_index, left in enumerate(patterns):
        if any(
            _conflict(candidate, fixed)
            for candidate in left.sessions
            for fixed in request.fixed_sessions
        ):
            model.Add(variables[left_index] == 0)
        for right_index in range(left_index + 1, len(patterns)):
            right = patterns[right_index]
            if left.vehicle_id != right.vehicle_id and any(
                _conflict(a, b) for a in left.sessions for b in right.sessions
            ):
                model.Add(variables[left_index] + variables[right_index] <= 1)

    for coefficients, available in rows:
        model.Add(
            sum(watts * variables[index] for index, watts in coefficients.items()) <= available
        )

    # DEMO_OPERATIONAL minimizes positive-duration sessions. A bounded rank
    # term makes ties reproducible after pattern IDs are canonically sorted.
    # G and W remain explicitly excluded until trusted approvals/evidence exist.
    if patterns:
        canonical_bound = len(patterns) * len(patterns)
        session_weight = canonical_bound + 1
        max_objective = sum(
            (session_weight * len(pattern.sessions) + index)
            for index, pattern in enumerate(patterns)
        )
        if max_objective > 2**53 - 1 or max_objective > _MAX_INTEGER:
            return _result(
                request,
                SelectionStatus.INVALID_INPUT,
                [
                    _diagnostic(
                        SelectionDiagnosticCode.INTEGER_OVERFLOW,
                        "objective coefficient bound exceeded",
                    )
                ],
            )
        model.Minimize(
            sum(
                (session_weight * len(pattern.sessions) + index) * variables[index]
                for index, pattern in enumerate(patterns)
            )
        )

    validation = model.Validate()
    if validation:
        return _result(
            request,
            SelectionStatus.MODEL_INVALID,
            [_diagnostic(SelectionDiagnosticCode.SOLVER_MODEL_INVALID, validation)],
        )
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = request.solver.max_time_seconds
    solver.parameters.random_seed = request.solver.random_seed
    solver.parameters.num_search_workers = request.solver.num_search_workers
    solver.parameters.log_search_progress = request.solver.log_search_progress
    status = solver.Solve(model)
    wall_time = monotonic() - started
    status_map = {
        cp_model.OPTIMAL: SelectionStatus.OPTIMAL,
        cp_model.FEASIBLE: SelectionStatus.FEASIBLE,
        cp_model.INFEASIBLE: SelectionStatus.INFEASIBLE,
        cp_model.MODEL_INVALID: SelectionStatus.MODEL_INVALID,
        cp_model.UNKNOWN: SelectionStatus.UNKNOWN,
    }
    mapped = status_map.get(status, SelectionStatus.UNKNOWN)
    has_incumbent = mapped in {SelectionStatus.OPTIMAL, SelectionStatus.FEASIBLE}
    selected = tuple(
        pattern
        for index, pattern in enumerate(patterns)
        if has_incumbent and solver.Value(variables[index]) == 1
    )
    return _result(
        request,
        mapped,
        [],
        selected=selected,
        wall_time_seconds=wall_time,
        solver_name="CP-SAT",
        solver_version=str(getattr(ortools, "__version__", "unknown")),
        has_feasible_incumbent=has_incumbent,
        objective_value=solver.ObjectiveValue() if has_incumbent else 0.0,
        best_bound=solver.BestObjectiveBound() if has_incumbent else 0.0,
    )
