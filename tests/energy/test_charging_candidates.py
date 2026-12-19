from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from app.charging import (
    CandidateGenerationConfig,
    CandidateGenerationRequest,
    CandidateGenerationStatus,
    CandidateProvenance,
    CandidateRejectionCode,
    CandidateRouteStatus,
    ChargingConnectorSpec,
    ChargingMode,
    ChargingOpportunity,
    ChargingProvenance,
    ChargingSessionRequest,
    ChargingStationSpec,
    ChargingVehicleLimits,
    ConnectorAvailabilitySpec,
    PowerBasis,
    ProposedChargingSession,
    RouteFeasibilityEvidence,
    StationCapacitySpec,
    TimeWindow,
    VehicleAvailabilitySpec,
    generate_charging_candidate_patterns,
    simulate_charging_session,
)

START = datetime(2025, 1, 1, 8, 0, tzinfo=UTC)
HORIZON = TimeWindow(START, START + timedelta(hours=4))


def _curve():
    from app.charging import ChargingCurve, ChargingCurvePoint

    return ChargingCurve(
        mode=ChargingMode.AC,
        points=(
            ChargingCurvePoint(0.0, 50.0),
            ChargingCurvePoint(0.8, 50.0),
            ChargingCurvePoint(1.0, 25.0),
        ),
        source="synthetic test curve",
        model_version="synthetic-curve-v1",
    )


def _request(
    *,
    target_soc: float = 0.4,
    opportunity_window: TimeWindow | None = None,
    mandatory: bool = True,
    allow_partial: bool = False,
    connectors: tuple[ConnectorAvailabilitySpec, ...] | None = None,
    station_connectors: tuple[ChargingConnectorSpec, ...] | None = None,
    station_power_kw: float = 40.0,
    route_evidence: tuple[RouteFeasibilityEvidence, ...] = (),
    config: CandidateGenerationConfig | None = None,
    opportunities: tuple[ChargingOpportunity, ...] | None = None,
    existing_sessions: tuple[ProposedChargingSession, ...] = (),
    existing_vehicle_availability: tuple[VehicleAvailabilitySpec, ...] = (),
) -> CandidateGenerationRequest:
    connector = ChargingConnectorSpec(
        station_id="station-1",
        connector_id="connector-1",
        connector_type="type2",
        mode=ChargingMode.AC,
        rated_power_kw=30.0,
        power_basis=PowerBasis.GRID_INPUT,
        efficiency=0.9,
    )
    station_connectors = station_connectors or (connector,)
    connectors = connectors or tuple(
        ConnectorAvailabilitySpec(
            connector_id=item.connector_id,
            station_id="station-1",
            connector_type=item.connector_type,
            mode=item.mode,
            status="available",
            available_windows=(HORIZON,),
            rated_power_kw=item.rated_power_kw,
            power_basis=item.power_basis,
        )
        for item in station_connectors
    )
    opportunity = ChargingOpportunity(
        opportunity_id="obligation-1",
        window=opportunity_window or TimeWindow(START, START + timedelta(hours=2)),
        target_soc=target_soc,
        mandatory=mandatory,
        allow_partial=allow_partial,
    )
    return CandidateGenerationRequest(
        vehicle=ChargingVehicleLimits(
            vehicle_id="vehicle-1",
            usable_capacity_kwh=50.0,
            initial_soc=0.2,
            maximum_battery_charge_power_kw=40.0,
            compatible_connector_types=frozenset({"type2"}),
            supported_modes=frozenset({ChargingMode.AC}),
            max_ac_input_power_kw=35.0,
            charging_curve=_curve(),
        ),
        station=ChargingStationSpec(
            station_id="station-1",
            status="active",
            shared_power_limit_kw=station_power_kw,
            shared_power_basis=PowerBasis.GRID_INPUT,
            operating_windows=(HORIZON,),
            connectors=station_connectors,
        ),
        connectors=connectors,
        vehicle_availability=VehicleAvailabilitySpec("vehicle-1", (HORIZON,)),
        station_capacity=StationCapacitySpec(
            station_id="station-1",
            status="active",
            operating_windows=(HORIZON,),
            maximum_power_kw=station_power_kw,
            power_basis=PowerBasis.GRID_INPUT,
        ),
        planning_horizon=HORIZON,
        opportunities=opportunities or (opportunity,),
        provenance=CandidateProvenance(
            charging=ChargingProvenance(
                vehicle_source="synthetic",
                station_source="synthetic",
                connector_source="synthetic",
                snapshot_id="charging-snapshot-1",
            ),
            availability_snapshot_id="availability-snapshot-1",
            source="synthetic test",
        ),
        route_evidence=route_evidence,
        existing_sessions=existing_sessions,
        existing_vehicle_availability=existing_vehicle_availability,
        config=config or CandidateGenerationConfig(max_patterns_per_vehicle=16),
    )


def test_generation_is_simulator_backed_and_deterministic() -> None:
    request = _request()

    first = generate_charging_candidate_patterns(request)
    second = generate_charging_candidate_patterns(request)

    assert first == second
    assert first.status is CandidateGenerationStatus.GENERATED
    assert first.patterns
    session = min(
        (item.sessions[0] for item in first.patterns if item.sessions),
        key=lambda item: item.start,
    )
    assert session.result.model_version == "charging-session-v1"
    assert session.start == START
    assert session.end > session.start
    assert session.route_status is CandidateRouteStatus.UNRESOLVED
    assert session.requested_battery_energy_kwh == pytest.approx(
        session.stored_battery_energy_kwh + session.unserved_battery_energy_kwh
    )


def test_input_order_does_not_change_normalized_output() -> None:
    connector_2 = ChargingConnectorSpec(
        station_id="station-1",
        connector_id="connector-2",
        connector_type="type2",
        mode=ChargingMode.AC,
        rated_power_kw=30.0,
        power_basis=PowerBasis.GRID_INPUT,
        efficiency=0.9,
    )
    first = _request(
        station_connectors=(
            connector_2,
            ChargingConnectorSpec(
                station_id="station-1",
                connector_id="connector-1",
                connector_type="type2",
                mode=ChargingMode.AC,
                rated_power_kw=30.0,
                power_basis=PowerBasis.GRID_INPUT,
                efficiency=0.9,
            ),
        )
    )
    second = replace(
        first, station=replace(first.station, connectors=tuple(reversed(first.station.connectors)))
    )

    assert generate_charging_candidate_patterns(first) == generate_charging_candidate_patterns(
        second
    )


def test_missing_provenance_is_invalid_input() -> None:
    request = _request()
    request = replace(
        request,
        provenance=CandidateProvenance(
            charging=ChargingProvenance(snapshot_id=""),
            availability_snapshot_id="",
        ),
    )

    result = generate_charging_candidate_patterns(request)

    assert result.status is CandidateGenerationStatus.INVALID_INPUT
    assert result.diagnostics[0].code is CandidateRejectionCode.INVALID_PROVENANCE


def test_incompatible_connector_is_rejected_with_typed_diagnostic() -> None:
    connector = ChargingConnectorSpec(
        station_id="station-1",
        connector_id="connector-ccs",
        connector_type="ccs",
        mode=ChargingMode.DC,
        rated_power_kw=50.0,
        power_basis=PowerBasis.BATTERY_OUTPUT,
        efficiency=1.0,
    )
    result = generate_charging_candidate_patterns(
        _request(
            station_connectors=(connector,),
            connectors=(
                ConnectorAvailabilitySpec(
                    connector_id="connector-ccs",
                    station_id="station-1",
                    connector_type="ccs",
                    mode=ChargingMode.DC,
                    status="available",
                    available_windows=(HORIZON,),
                    rated_power_kw=50.0,
                    power_basis=PowerBasis.BATTERY_OUTPUT,
                ),
            ),
        )
    )

    assert result.status is CandidateGenerationStatus.NO_CANDIDATES
    assert any(
        item.code is CandidateRejectionCode.INCOMPATIBLE_CONNECTOR for item in result.diagnostics
    )


def test_route_context_is_unresolved_or_required() -> None:
    unresolved = generate_charging_candidate_patterns(_request())
    required = generate_charging_candidate_patterns(
        _request(config=CandidateGenerationConfig(require_route_feasibility=True))
    )

    assert unresolved.patterns[0].route_status is CandidateRouteStatus.UNRESOLVED
    assert required.status is CandidateGenerationStatus.UNAVAILABLE
    assert any(
        item.code is CandidateRejectionCode.ROUTE_FEASIBILITY_UNAVAILABLE
        for item in required.diagnostics
    )


def test_route_energy_deficit_is_not_repaired_by_charging() -> None:
    evidence = RouteFeasibilityEvidence(
        evidence_id="route-evidence-1",
        opportunity_id="obligation-1",
        status=CandidateRouteStatus.INFEASIBLE,
        detail="energy deficit before station",
        energy_model_version="longitudinal-energy-v1",
    )
    result = generate_charging_candidate_patterns(
        _request(
            route_evidence=(evidence,),
            config=CandidateGenerationConfig(require_route_feasibility=True),
        )
    )

    assert result.status is CandidateGenerationStatus.NO_CANDIDATES
    assert any(
        item.code is CandidateRejectionCode.ROUTE_ENERGY_INFEASIBLE for item in result.diagnostics
    )


def test_partial_result_requires_explicit_best_effort_policy() -> None:
    partial_window = TimeWindow(START, START + timedelta(minutes=5))
    rejected = generate_charging_candidate_patterns(
        _request(
            target_soc=0.9,
            opportunity_window=partial_window,
            allow_partial=False,
        )
    )
    accepted = generate_charging_candidate_patterns(
        _request(
            target_soc=0.9,
            opportunity_window=partial_window,
            mandatory=False,
            allow_partial=True,
        )
    )

    assert rejected.status is CandidateGenerationStatus.NO_CANDIDATES
    assert any(
        item.code is CandidateRejectionCode.PARTIAL_NOT_PERMITTED for item in rejected.diagnostics
    )
    assert accepted.patterns
    assert accepted.patterns[0].sessions[0].result.status.value == "PARTIAL"


def test_zero_energy_obligation_is_resource_free() -> None:
    result = generate_charging_candidate_patterns(_request(target_soc=0.2))

    assert result.status is CandidateGenerationStatus.GENERATED
    pattern = result.patterns[0]
    assert pattern.sessions[0].start == pattern.sessions[0].end
    assert pattern.session_count == 0
    assert pattern.stored_battery_energy_kwh == 0.0
    assert pattern.sessions[0].power_trace == ()


def test_multiple_sessions_chain_soc_and_remain_ordered() -> None:
    opportunities = (
        ChargingOpportunity(
            "obligation-1",
            TimeWindow(START, START + timedelta(hours=1)),
            target_soc=0.4,
        ),
        ChargingOpportunity(
            "obligation-2",
            TimeWindow(START + timedelta(hours=2), START + timedelta(hours=3)),
            target_soc=0.6,
        ),
    )
    result = generate_charging_candidate_patterns(_request(opportunities=opportunities))

    assert result.status is CandidateGenerationStatus.GENERATED
    pattern = result.patterns[0]
    assert len(pattern.sessions) == 2
    assert pattern.sessions[0].end <= pattern.sessions[1].start
    assert pattern.sessions[0].final_soc == pytest.approx(pattern.sessions[1].initial_soc)


def test_generation_limit_is_explicit_and_deterministic() -> None:
    config = CandidateGenerationConfig(
        max_start_slots=96,
        max_candidates_per_opportunity=1,
        max_patterns_per_vehicle=1,
    )
    result = generate_charging_candidate_patterns(_request(config=config))

    assert result.status is CandidateGenerationStatus.LIMIT_REACHED
    assert result.limit_reached
    assert any(
        item.code is CandidateRejectionCode.CANDIDATE_POLICY_LIMIT for item in result.diagnostics
    )


def test_existing_station_load_can_reject_candidate() -> None:
    existing = ProposedChargingSession(
        session_id="existing-1",
        vehicle_id="vehicle-2",
        station_id="station-1",
        connector_id="connector-1",
        connector_type="type2",
        mode=ChargingMode.AC,
        start=START,
        end=START + timedelta(hours=1),
        power_basis=PowerBasis.GRID_INPUT,
        constant_power_kw=30.0,
    )
    result = generate_charging_candidate_patterns(
        _request(
            station_power_kw=40.0,
            opportunity_window=TimeWindow(START, START + timedelta(hours=1)),
            existing_sessions=(existing,),
            existing_vehicle_availability=(VehicleAvailabilitySpec("vehicle-2", (HORIZON,)),),
        )
    )

    assert result.status is CandidateGenerationStatus.NO_CANDIDATES
    assert any(
        item.code is CandidateRejectionCode.STATION_CAPACITY_CONFLICT for item in result.diagnostics
    )


def test_candidate_contract_rejects_inconsistent_accounting() -> None:
    request = _request()
    result = simulate_charging_session(
        ChargingSessionRequest(
            vehicle=request.vehicle,
            station=request.station,
            connector_id="connector-1",
            requested_start=START,
            latest_end=START + timedelta(hours=1),
            target_soc=0.4,
            provenance=request.provenance.charging,
        )
    )
    from app.charging import ChargingCandidateSession

    with pytest.raises(ValueError, match="energy"):
        ChargingCandidateSession(
            candidate_session_id="candidate-session-1",
            vehicle_id="vehicle-1",
            opportunity_id="obligation-1",
            station_id="station-1",
            connector_id="connector-1",
            connector_type="type2",
            mode=ChargingMode.AC,
            power_basis=PowerBasis.GRID_INPUT,
            start=result.start,
            end=result.end,
            usable_capacity_kwh=50.0,
            result=replace(result, unserved_battery_energy_kwh=1.0),
            route_status=CandidateRouteStatus.UNRESOLVED,
            provenance=request.provenance,
        )


def test_candidate_contract_rejects_trace_and_result_mismatches() -> None:
    request = _request()
    result = simulate_charging_session(
        ChargingSessionRequest(
            vehicle=request.vehicle,
            station=request.station,
            connector_id="connector-1",
            requested_start=START,
            latest_end=START + timedelta(hours=1),
            target_soc=0.4,
            provenance=request.provenance.charging,
        )
    )
    from app.charging import ChargingCandidateSession

    common = dict(
        candidate_session_id="candidate-session-2",
        vehicle_id="vehicle-1",
        opportunity_id="obligation-1",
        station_id="station-1",
        connector_id="connector-1",
        connector_type="type2",
        mode=ChargingMode.AC,
        power_basis=PowerBasis.GRID_INPUT,
        start=result.start,
        end=result.end,
        usable_capacity_kwh=50.0,
        route_status=CandidateRouteStatus.UNRESOLVED,
        provenance=request.provenance,
    )
    with pytest.raises(ValueError, match="final SOC"):
        ChargingCandidateSession(
            **common, result=replace(result, final_soc=result.final_soc - 0.01)
        )
    with pytest.raises(ValueError, match="grid and station"):
        ChargingCandidateSession(**common, result=replace(result, grid_energy_kwh=0.0))
    with pytest.raises(ValueError, match="duration"):
        ChargingCandidateSession(
            **common, result=replace(result, duration_s=result.duration_s + 1.0)
        )


def test_connector_can_close_after_a_candidate_finishes() -> None:
    request = _request(
        opportunity_window=TimeWindow(START, START + timedelta(hours=2)),
    )
    connector = replace(
        request.connectors[0],
        available_windows=(TimeWindow(START, START + timedelta(hours=1)),),
    )
    result = generate_charging_candidate_patterns(replace(request, connectors=(connector,)))

    assert result.patterns
    assert all(
        session.end <= START + timedelta(hours=1)
        for pattern in result.patterns
        for session in pattern.sessions
    )


def test_empty_pattern_identity_binds_vehicle_and_canonical_scope():
    request = _request(
        mandatory=False, config=CandidateGenerationConfig(include_empty_pattern=True)
    )
    first = request.opportunities[0]
    second = replace(
        first, opportunity_id="second", window=TimeWindow(START + timedelta(hours=2), HORIZON.end)
    )
    request = replace(request, opportunities=(first, second))

    def empty(req):
        return next(p for p in generate_charging_candidate_patterns(req).patterns if not p.sessions)

    original = empty(request)
    assert original == empty(request) == empty(replace(request, opportunities=(second, first)))
    other = empty(
        replace(
            request,
            vehicle=replace(request.vehicle, vehicle_id="v2"),
            vehicle_availability=replace(request.vehicle_availability, vehicle_id="v2"),
        )
    )
    assert other.pattern_id != original.pattern_id
    assert empty(replace(request, opportunities=(first,))).pattern_id != original.pattern_id
    assert (
        empty(
            replace(request, provenance=replace(request.provenance, availability_snapshot_id="new"))
        ).pattern_id
        != original.pattern_id
    )
    from app.charging import ChargingSelectionRequest, SelectionStatus, solve_charging_selection

    selected = solve_charging_selection(ChargingSelectionRequest((original, other), HORIZON))
    assert selected.status is SelectionStatus.OPTIMAL
    assert len(selected.selected_pattern_ids) == 2


def test_generation_rejects_naive_connector_block_before_comparison():
    from app.charging import AvailabilityBlock, AvailabilityBlockCode

    request = _request()
    block = AvailabilityBlock(
        START.replace(tzinfo=None), HORIZON.end, AvailabilityBlockCode.MAINTENANCE
    )
    connector = replace(request.connectors[0], blocks=(block,))
    result = generate_charging_candidate_patterns(replace(request, connectors=(connector,)))
    assert result.status is CandidateGenerationStatus.INVALID_INPUT
