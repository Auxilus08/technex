from datetime import UTC, datetime, timedelta
from math import inf, nan

from app.charging import (
    AvailabilityBlock,
    AvailabilityBlockCode,
    CapacityDiagnosticCode,
    CapacityPowerInterval,
    CapacityStatus,
    ChargingMode,
    ConnectorAvailabilitySpec,
    PowerBasis,
    ProposedChargingSession,
    StationCapacitySpec,
    TimeWindow,
    VehicleAvailabilitySpec,
    validate_station_capacity,
)

START = datetime(2025, 1, 1, 8, 0, tzinfo=UTC)
END = START + timedelta(hours=4)


def _connector(connector_id: str) -> ConnectorAvailabilitySpec:
    return ConnectorAvailabilitySpec(
        connector_id=connector_id,
        station_id="station-1",
        connector_type="type2",
        mode=ChargingMode.AC,
        status="available",
        available_windows=(TimeWindow(START, END),),
        rated_power_kw=100.0,
        power_basis=PowerBasis.GRID_INPUT,
    )


def _station(power_kw: float = 100.0) -> StationCapacitySpec:
    return StationCapacitySpec(
        station_id="station-1",
        status="active",
        operating_windows=(TimeWindow(START, END),),
        maximum_power_kw=power_kw,
        power_basis=PowerBasis.GRID_INPUT,
    )


def _vehicle(vehicle_id: str = "vehicle-1") -> VehicleAvailabilitySpec:
    return VehicleAvailabilitySpec(vehicle_id, (TimeWindow(START, END),))


def _session(
    session_id: str,
    connector_id: str,
    start: datetime = START,
    end: datetime = START + timedelta(hours=1),
    power_kw: float = 40.0,
    vehicle_id: str | None = None,
    profile: tuple[CapacityPowerInterval, ...] = (),
) -> ProposedChargingSession:
    return ProposedChargingSession(
        session_id=session_id,
        vehicle_id=vehicle_id or session_id,
        station_id="station-1",
        connector_id=connector_id,
        connector_type="type2",
        mode=ChargingMode.AC,
        start=start,
        end=end,
        power_basis=PowerBasis.GRID_INPUT,
        constant_power_kw=None if profile else power_kw,
        power_profile=profile,
    )


def _validate(
    sessions: tuple[ProposedChargingSession, ...],
    *,
    connectors: tuple[ConnectorAvailabilitySpec, ...] = (_connector("c1"), _connector("c2")),
    station_power_kw: float = 100.0,
    vehicles: tuple[VehicleAvailabilitySpec, ...] | None = None,
):
    return validate_station_capacity(
        _station(station_power_kw),
        connectors,
        vehicles or tuple(_vehicle(session.vehicle_id) for session in sessions),
        sessions,
    )


def test_different_connectors_can_host_non_overlapping_resources() -> None:
    result = _validate((_session("s1", "c1"), _session("s2", "c2")))

    assert result.status is CapacityStatus.FEASIBLE
    assert result.feasible
    assert len(result.evaluated_intervals) == 1
    assert result.evaluated_intervals[0].aggregate_power_kw == 80.0


def test_overlapping_sessions_on_same_connector_conflict() -> None:
    result = _validate((_session("s1", "c1"), _session("s2", "c1")))

    assert result.status is CapacityStatus.INFEASIBLE
    assert any(
        d.code is CapacityDiagnosticCode.CONNECTOR_CONFLICT for d in result.connector_conflicts
    )


def test_adjacent_sessions_do_not_conflict() -> None:
    result = _validate(
        (
            _session("s1", "c1"),
            _session("s2", "c1", start=START + timedelta(hours=1), end=START + timedelta(hours=2)),
        )
    )

    assert result.status is CapacityStatus.FEASIBLE
    assert not result.connector_conflicts


def test_partial_and_contained_overlap_is_detected() -> None:
    result = _validate(
        (
            _session("outer", "c1"),
            _session(
                "inner",
                "c1",
                start=START + timedelta(minutes=15),
                end=START + timedelta(minutes=30),
            ),
        )
    )

    assert result.status is CapacityStatus.INFEASIBLE
    conflict = result.connector_conflicts[0]
    assert conflict.start == START + timedelta(minutes=15)
    assert conflict.end == START + timedelta(minutes=30)


def test_maintenance_and_reservation_conflicts_are_structured() -> None:
    connector = ConnectorAvailabilitySpec(
        connector_id="c1",
        station_id="station-1",
        connector_type="type2",
        mode=ChargingMode.AC,
        status="available",
        available_windows=(TimeWindow(START, END),),
        rated_power_kw=100.0,
        power_basis=PowerBasis.GRID_INPUT,
        blocks=(
            AvailabilityBlock(
                START + timedelta(minutes=10),
                START + timedelta(minutes=20),
                AvailabilityBlockCode.MAINTENANCE,
            ),
            AvailabilityBlock(
                START + timedelta(minutes=30),
                START + timedelta(minutes=40),
                AvailabilityBlockCode.RESERVATION,
                "r1",
            ),
        ),
    )
    result = _validate(
        (_session("s1", "c1", end=START + timedelta(hours=1)),),
        connectors=(connector, _connector("c2")),
    )

    codes = {diagnostic.code for diagnostic in result.availability_violations}
    assert result.status is CapacityStatus.UNAVAILABLE
    assert CapacityDiagnosticCode.CONNECTOR_MAINTENANCE in codes
    assert CapacityDiagnosticCode.CONNECTOR_RESERVED in codes


def test_incompatible_connector_is_infeasible_diagnostic() -> None:
    session = _session("s1", "c1")
    session = ProposedChargingSession(
        session_id=session.session_id,
        vehicle_id=session.vehicle_id,
        station_id=session.station_id,
        connector_id=session.connector_id,
        connector_type="ccs",
        mode=ChargingMode.DC,
        start=session.start,
        end=session.end,
        power_basis=session.power_basis,
        constant_power_kw=session.constant_power_kw,
    )
    result = _validate((session,))

    assert result.status is CapacityStatus.INFEASIBLE
    assert any(
        d.code is CapacityDiagnosticCode.INCOMPATIBLE_CONNECTOR for d in result.connector_conflicts
    )


def test_station_capacity_violation_and_exact_boundary() -> None:
    exceeded = _validate(
        (_session("s1", "c1", power_kw=60), _session("s2", "c2", power_kw=50)), station_power_kw=100
    )
    exact = _validate(
        (_session("s1", "c1", power_kw=50), _session("s2", "c2", power_kw=50)), station_power_kw=100
    )

    assert exceeded.status is CapacityStatus.INFEASIBLE
    assert exceeded.power_violations[0].start == START
    assert exact.status is CapacityStatus.FEASIBLE


def test_variable_power_is_evaluated_at_event_boundaries() -> None:
    profile = (
        CapacityPowerInterval(START, START + timedelta(minutes=30), 20.0),
        CapacityPowerInterval(START + timedelta(minutes=30), START + timedelta(hours=1), 80.0),
    )
    result = _validate(
        (_session("s1", "c1", profile=profile), _session("s2", "c2", power_kw=30.0)),
        station_power_kw=100,
    )

    assert result.status is CapacityStatus.INFEASIBLE
    assert [item.aggregate_power_kw for item in result.evaluated_intervals] == [50.0, 110.0]
    assert result.power_violations[0].start == START + timedelta(minutes=30)


def test_naive_timestamps_are_invalid_input() -> None:
    session = _session("s1", "c1", start=datetime(2025, 1, 1, 8), end=datetime(2025, 1, 1, 9))
    result = _validate((session,))

    assert result.status is CapacityStatus.INVALID_INPUT
    assert any(d.code is CapacityDiagnosticCode.NAIVE_TIMESTAMP for d in result.diagnostics)


def test_vehicle_and_station_window_violations_are_unavailable() -> None:
    session = _session("s1", "c1", start=START + timedelta(hours=3), end=START + timedelta(hours=5))
    result = _validate((session,), vehicles=(_vehicle("s1"),))

    assert result.status is CapacityStatus.UNAVAILABLE
    assert any(
        d.code is CapacityDiagnosticCode.STATION_CLOSED for d in result.availability_violations
    )
    assert any(
        d.code is CapacityDiagnosticCode.VEHICLE_OUTSIDE_AVAILABILITY
        for d in result.availability_violations
    )


def test_empty_sessions_are_feasible_and_duplicate_ids_are_invalid() -> None:
    empty = _validate(())
    duplicate = _validate((_session("same", "c1"), _session("same", "c2")))

    assert empty.status is CapacityStatus.FEASIBLE
    assert duplicate.status is CapacityStatus.INVALID_INPUT
    assert any(d.code is CapacityDiagnosticCode.DUPLICATE_SESSION_ID for d in duplicate.diagnostics)


def test_duplicate_vehicle_ids_are_invalid() -> None:
    result = _validate(
        (_session("s1", "c1"),),
        vehicles=(_vehicle("s1"), _vehicle("s1")),
    )

    assert result.status is CapacityStatus.INVALID_INPUT
    assert any(d.code is CapacityDiagnosticCode.DUPLICATE_VEHICLE_ID for d in result.diagnostics)


def test_connector_power_specification_is_required_and_valid() -> None:
    for rated_power_kw in (None, 0.0, -1.0, inf, nan):
        connector = ConnectorAvailabilitySpec(
            connector_id="c1",
            station_id="station-1",
            connector_type="type2",
            mode=ChargingMode.AC,
            status="available",
            available_windows=(TimeWindow(START, END),),
            rated_power_kw=rated_power_kw,
            power_basis=PowerBasis.GRID_INPUT,
        )
        result = _validate((_session("s1", "c1"),), connectors=(connector, _connector("c2")))
        assert result.status is CapacityStatus.INVALID_INPUT
        assert any(d.code is CapacityDiagnosticCode.INVALID_POWER for d in result.diagnostics)

    missing_basis = ConnectorAvailabilitySpec(
        connector_id="c1",
        station_id="station-1",
        connector_type="type2",
        mode=ChargingMode.AC,
        status="available",
        available_windows=(TimeWindow(START, END),),
        rated_power_kw=100.0,
    )
    result = _validate((_session("s1", "c1"),), connectors=(missing_basis, _connector("c2")))
    assert result.status is CapacityStatus.INVALID_INPUT
    assert any(d.code is CapacityDiagnosticCode.INVALID_POWER for d in result.diagnostics)


def test_connector_power_basis_must_match_station_basis() -> None:
    connector = ConnectorAvailabilitySpec(
        connector_id="c1",
        station_id="station-1",
        connector_type="type2",
        mode=ChargingMode.AC,
        status="available",
        available_windows=(TimeWindow(START, END),),
        rated_power_kw=100.0,
        power_basis=PowerBasis.BATTERY_OUTPUT,
    )
    result = _validate((_session("s1", "c1"),), connectors=(connector, _connector("c2")))

    assert result.status is CapacityStatus.INVALID_INPUT
    assert any(d.code is CapacityDiagnosticCode.INVALID_POWER for d in result.diagnostics)

    session = _session("s1", "c1")
    mismatched_session = ProposedChargingSession(
        session_id=session.session_id,
        vehicle_id=session.vehicle_id,
        station_id=session.station_id,
        connector_id=session.connector_id,
        connector_type=session.connector_type,
        mode=session.mode,
        start=session.start,
        end=session.end,
        power_basis=PowerBasis.BATTERY_OUTPUT,
        constant_power_kw=session.constant_power_kw,
    )
    result = _validate((mismatched_session,))
    assert result.status is CapacityStatus.INVALID_INPUT
    assert any(d.code is CapacityDiagnosticCode.INVALID_POWER_PROFILE for d in result.diagnostics)


def test_connector_rating_is_an_upper_bound_with_exact_boundary_allowed() -> None:
    exact = _validate((_session("s1", "c1", power_kw=100.0),))
    exceeded = _validate((_session("s1", "c1", power_kw=100.1),))

    assert exact.status is CapacityStatus.FEASIBLE
    assert exceeded.status is CapacityStatus.INFEASIBLE
    assert any(
        d.code is CapacityDiagnosticCode.CONNECTOR_POWER_VIOLATION
        for d in exceeded.connector_conflicts
    )


def test_mixed_naive_and_aware_profile_timestamps_are_structured_invalid_input() -> None:
    profile = (
        CapacityPowerInterval(datetime(2025, 1, 1, 8), START + timedelta(minutes=30), 20.0),
        CapacityPowerInterval(START + timedelta(minutes=30), START + timedelta(hours=1), 80.0),
    )
    result = _validate((_session("s1", "c1", profile=profile),))

    assert result.status is CapacityStatus.INVALID_INPUT
    assert any(d.code is CapacityDiagnosticCode.NAIVE_TIMESTAMP for d in result.diagnostics)


def test_unavailable_connector_takes_precedence_over_incompatibility() -> None:
    connector = ConnectorAvailabilitySpec(
        connector_id="c1",
        station_id="station-1",
        connector_type="type2",
        mode=ChargingMode.AC,
        status="out_of_service",
        available_windows=(TimeWindow(START, END),),
        rated_power_kw=100.0,
        power_basis=PowerBasis.GRID_INPUT,
    )
    session = _session("s1", "c1")
    incompatible = ProposedChargingSession(
        session_id=session.session_id,
        vehicle_id=session.vehicle_id,
        station_id=session.station_id,
        connector_id=session.connector_id,
        connector_type="ccs",
        mode=ChargingMode.DC,
        start=session.start,
        end=session.end,
        power_basis=session.power_basis,
        constant_power_kw=session.constant_power_kw,
    )
    result = _validate((incompatible,), connectors=(connector, _connector("c2")))

    assert result.status is CapacityStatus.UNAVAILABLE
    assert any(d.code is CapacityDiagnosticCode.CONNECTOR_UNAVAILABLE for d in result.diagnostics)
    assert any(d.code is CapacityDiagnosticCode.INCOMPATIBLE_CONNECTOR for d in result.diagnostics)


def test_capacity_result_exposes_validator_model_version() -> None:
    from app.charging import CAPACITY_VALIDATOR_MODEL_VERSION

    result = _validate(())

    assert result.model_version == CAPACITY_VALIDATOR_MODEL_VERSION


def test_multiple_simultaneous_violations_are_preserved() -> None:
    sessions = (_session("s1", "c1", power_kw=80), _session("s2", "c1", power_kw=80))
    result = _validate(sessions, station_power_kw=100)

    assert result.status is CapacityStatus.INFEASIBLE
    assert result.connector_conflicts
    assert result.power_violations


def test_results_are_deterministic_under_input_reordering() -> None:
    sessions = (_session("s2", "c2", power_kw=60), _session("s1", "c1", power_kw=40))
    first = _validate(sessions)
    second = _validate(tuple(reversed(sessions)))

    assert first == second
