from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import app.charging.selection as selection_module
import pytest
from app.charging import (
    AvailabilityBlock,
    AvailabilityBlockCode,
    CandidateGenerationConfig,
    CapacityPowerInterval,
    ChargingCompletion,
    ChargingCurvePoint,
    ChargingSelectionRequest,
    PowerBasis,
    ProposedChargingSession,
    SelectionDiagnosticCode,
    SelectionSolverConfig,
    SelectionStatus,
    StationCapacitySpec,
    TimeWindow,
    VehicleAvailabilitySpec,
    generate_charging_candidate_patterns,
    solve_charging_selection,
)

from tests.energy.test_charging_candidates import HORIZON, START, _request


def _generated_request():
    request = _request(config=CandidateGenerationConfig(max_patterns_per_vehicle=2))
    generated = generate_charging_candidate_patterns(request)
    assert generated.patterns
    return request, generated


def _two_vehicle_patterns(*, same_connector: bool, station_power_kw: float = 40.0):
    request = _request(
        station_power_kw=station_power_kw,
        config=CandidateGenerationConfig(max_patterns_per_vehicle=2),
    )
    generated = generate_charging_candidate_patterns(request)
    assert generated.patterns
    first = generated.patterns[0]
    source = first.sessions[0]
    second_session = replace(
        source,
        candidate_session_id="candidate-session-vehicle-2",
        vehicle_id="vehicle-2",
        opportunity_id="obligation-2",
        opportunity=replace(source.opportunity, opportunity_id="obligation-2"),
        connector_id=source.connector_id if same_connector else "connector-2",
    )
    second = replace(
        first,
        pattern_id="pattern-vehicle-2",
        vehicle_id="vehicle-2",
        sessions=(second_session,),
        served_opportunity_ids=("obligation-2",),
    )
    return request, (first, second)


def test_empty_candidate_set_is_a_valid_empty_model_when_solver_is_available() -> None:
    request = _request()
    selection = ChargingSelectionRequest(
        patterns=(),
        planning_horizon=request.planning_horizon,
        station_capacities=(request.station_capacity,),
    )
    result = solve_charging_selection(selection)

    assert result.status is SelectionStatus.OPTIMAL
    assert result.solver_name == "CP-SAT"
    assert result.solver_version == "9.15.6755"
    assert result.selected_pattern_ids == ()


def test_demo_objective_prefers_no_charge_and_reports_excluded_objectives() -> None:
    request, generated = _generated_request()
    charged = generated.patterns[0]
    source = replace(charged.sessions[0].opportunity, mandatory=False)
    optional_session = replace(charged.sessions[0], opportunity=source)
    charged = replace(
        charged, sessions=(optional_session,), served_opportunity_ids=(source.opportunity_id,)
    )
    empty = replace(charged, pattern_id="zz-empty", sessions=(), served_opportunity_ids=())
    result = solve_charging_selection(
        ChargingSelectionRequest(
            patterns=(charged, empty),
            planning_horizon=request.planning_horizon,
            station_capacities=(request.station_capacity,),
            required_vehicle_ids=(charged.vehicle_id,),
        )
    )

    assert result.status is SelectionStatus.OPTIMAL
    assert result.selected_pattern_ids == ("zz-empty",)
    assert result.objective_name == "positive_sessions_then_canonical"
    assert result.profile.value == "DEMO_OPERATIONAL"
    assert result.excluded_objectives == ("G:grid_energy", "W:charging_delay")


def test_required_vehicle_scope_rejects_incomplete_candidate_library() -> None:
    request, generated = _generated_request()
    result = solve_charging_selection(
        ChargingSelectionRequest(
            patterns=generated.patterns,
            planning_horizon=request.planning_horizon,
            station_capacities=(request.station_capacity,),
            required_vehicle_ids=("vehicle-1", "missing-vehicle"),
        )
    )
    assert result.status is SelectionStatus.INVALID_INPUT


def test_duplicate_pattern_ids_are_rejected_before_solver() -> None:
    request, generated = _generated_request()
    duplicate = replace(generated.patterns[0], pattern_id=generated.patterns[1].pattern_id)
    selection = ChargingSelectionRequest(
        patterns=(duplicate, replace(generated.patterns[1])),
        planning_horizon=request.planning_horizon,
        station_capacities=(request.station_capacity,),
    )

    result = solve_charging_selection(selection)

    assert result.status is SelectionStatus.INVALID_INPUT
    assert any(
        item.code is SelectionDiagnosticCode.DUPLICATE_PATTERN_ID for item in result.diagnostics
    )


def test_mandatory_obligation_is_not_silently_dropped() -> None:
    request, generated = _generated_request()
    selection = ChargingSelectionRequest(
        patterns=generated.patterns,
        planning_horizon=request.planning_horizon,
        station_capacities=(request.station_capacity,),
        mandatory_obligation_ids=("missing-obligation",),
        obligation_owners=(("missing-obligation", "vehicle-1"),),
    )

    result = solve_charging_selection(selection)

    assert result.status is SelectionStatus.INFEASIBLE
    assert not result.has_feasible_incumbent
    assert result.selected_pattern_ids == ()


def test_repeated_execution_is_normalized_and_deterministic_when_solver_available() -> None:
    request, generated = _generated_request()
    selection = ChargingSelectionRequest(
        patterns=tuple(reversed(generated.patterns)),
        planning_horizon=request.planning_horizon,
        station_capacities=(request.station_capacity,),
        mandatory_obligation_ids=("obligation-1",),
        obligation_owners=(("obligation-1", "vehicle-1"),),
        solver=SelectionSolverConfig(max_time_seconds=1.0),
    )

    first = solve_charging_selection(selection)
    second = solve_charging_selection(selection)

    assert first.status in {SelectionStatus.OPTIMAL, SelectionStatus.FEASIBLE}
    assert first.selected_pattern_ids == second.selected_pattern_ids
    assert (
        first.selected_pattern_ids
        == solve_charging_selection(
            replace(selection, patterns=generated.patterns)
        ).selected_pattern_ids
    )


def test_same_connector_overlap_is_infeasible() -> None:
    request, patterns = _two_vehicle_patterns(same_connector=True, station_power_kw=100.0)
    result = solve_charging_selection(
        ChargingSelectionRequest(
            patterns=patterns,
            planning_horizon=request.planning_horizon,
            station_capacities=(request.station_capacity,),
        )
    )

    assert result.status is SelectionStatus.INFEASIBLE


def test_different_connectors_are_still_limited_by_station_capacity() -> None:
    request, patterns = _two_vehicle_patterns(same_connector=False, station_power_kw=40.0)
    result = solve_charging_selection(
        ChargingSelectionRequest(
            patterns=patterns,
            planning_horizon=request.planning_horizon,
            station_capacities=(request.station_capacity,),
        )
    )

    assert result.status is SelectionStatus.INFEASIBLE


def test_fixed_session_conflict_disables_a_pattern() -> None:
    request, generated = _generated_request()
    candidate = generated.patterns[0].sessions[0]
    fixed = ProposedChargingSession(
        session_id="fixed",
        vehicle_id="vehicle-9",
        station_id=candidate.station_id,
        connector_id=candidate.connector_id,
        connector_type=candidate.connector_type,
        mode=candidate.mode,
        start=candidate.start,
        end=candidate.end,
        power_basis=candidate.power_basis,
        constant_power_kw=0.0,
    )
    result = solve_charging_selection(
        ChargingSelectionRequest(
            patterns=(generated.patterns[0],),
            planning_horizon=request.planning_horizon,
            station_capacities=(request.station_capacity,),
            fixed_connectors=request.connectors,
            fixed_sessions=(fixed,),
        )
    )

    assert result.status is SelectionStatus.INFEASIBLE


def test_connector_ids_are_scoped_by_station() -> None:
    request, patterns = _two_vehicle_patterns(same_connector=True, station_power_kw=100.0)
    second_session = replace(patterns[1].sessions[0], station_id="station-2")
    second = replace(patterns[1], sessions=(second_session,))
    second_capacity = StationCapacitySpec(
        station_id="station-2",
        status="active",
        operating_windows=(request.planning_horizon,),
        maximum_power_kw=100.0,
        power_basis=request.station_capacity.power_basis,
    )
    result = solve_charging_selection(
        ChargingSelectionRequest(
            patterns=(patterns[0], second),
            planning_horizon=request.planning_horizon,
            station_capacities=(request.station_capacity, second_capacity),
        )
    )

    assert result.status is SelectionStatus.OPTIMAL
    assert len(result.selected_pattern_ids) == 2


def test_malformed_fixed_session_is_rejected() -> None:
    request, generated = _generated_request()
    candidate = generated.patterns[0].sessions[0]
    malformed = ProposedChargingSession(
        session_id="fixed-without-power",
        vehicle_id="vehicle-9",
        station_id=candidate.station_id,
        connector_id=candidate.connector_id,
        connector_type=candidate.connector_type,
        mode=candidate.mode,
        start=candidate.start,
        end=candidate.end,
        power_basis=candidate.power_basis,
    )
    result = solve_charging_selection(
        ChargingSelectionRequest(
            patterns=(generated.patterns[0],),
            planning_horizon=request.planning_horizon,
            station_capacities=(request.station_capacity,),
            fixed_connectors=request.connectors,
            fixed_sessions=(malformed,),
        )
    )

    assert result.status is SelectionStatus.INVALID_INPUT
    assert any(
        item.code is SelectionDiagnosticCode.INVALID_FIXED_SESSION for item in result.diagnostics
    )


def _selection(patterns=(), *, limit=40.0, fixed=(), connectors=None, mandatory=False):
    request = _request(station_power_kw=limit)
    return ChargingSelectionRequest(
        patterns,
        HORIZON,
        (request.station_capacity,),
        fixed,
        mandatory_obligation_ids=("obligation-1",) if mandatory else (),
        obligation_owners=(("obligation-1", "vehicle-1"),) if mandatory else (),
        fixed_connectors=(request.connectors if connectors is None and fixed else connectors or ()),
    )


def _fixed(**changes):
    connector = _request().connectors[0]
    return replace(
        ProposedChargingSession(
            "fixed",
            "vehicle-9",
            connector.station_id,
            connector.connector_id,
            connector.connector_type,
            connector.mode,
            START,
            START + timedelta(minutes=5),
            connector.power_basis,
            10.0,
        ),
        **changes,
    )


def _invalid(request, code=None):
    result = solve_charging_selection(request)
    assert result.status is SelectionStatus.INVALID_INPUT
    assert not result.has_feasible_incumbent and not result.selected_patterns
    if code:
        assert code in {d.code for d in result.diagnostics}


def _first(request):
    return next(
        p
        for p in generate_charging_candidate_patterns(request).patterns
        if p.sessions[0].start == START
    )


def _taper_request(index):
    request = _request()
    curve = replace(
        request.vehicle.charging_curve,
        points=(
            ChargingCurvePoint(0, 27),
            ChargingCurvePoint(0.2, 27),
            ChargingCurvePoint(0.4, 10),
            ChargingCurvePoint(1, 10),
        ),
    )
    vehicle_id = f"vehicle-{index}"
    connector_id = f"connector-{index}"
    return replace(
        request,
        vehicle=replace(request.vehicle, vehicle_id=vehicle_id, charging_curve=curve),
        vehicle_availability=VehicleAvailabilitySpec(vehicle_id, (HORIZON,)),
        opportunities=(replace(request.opportunities[0], opportunity_id=f"obligation-{index}"),),
        station=replace(
            request.station,
            connectors=(replace(request.station.connectors[0], connector_id=connector_id),),
        ),
        connectors=(replace(request.connectors[0], connector_id=connector_id),),
    )


def test_tapering_pair_uses_sixty_kw_peak_not_thirty_eight_kw_average():
    pair = tuple(_first(_taper_request(i)) for i in (1, 2))
    pieces = [p.sessions[0].power_trace[0] for p in pair]
    assert sum(piece.station_power_kw for piece in pieces) == pytest.approx(38.03444, abs=1e-5)
    assert sum(piece.station_peak_power_kw for piece in pieces) == 60
    for limit in (40, 59.9999):
        assert (
            solve_charging_selection(_selection(pair, limit=limit)).status
            is SelectionStatus.INFEASIBLE
        )
    assert solve_charging_selection(_selection(pair, limit=60)).status is SelectionStatus.OPTIMAL


def test_generator_screens_taper_peak_against_fixed_load():
    request = _taper_request(2)
    fixed = _fixed(constant_power_kw=11, end=HORIZON.end)
    request = replace(
        request,
        connectors=(*request.connectors, *_request().connectors),
        existing_sessions=(fixed,),
        existing_vehicle_availability=(VehicleAvailabilitySpec(fixed.vehicle_id, (HORIZON,)),),
    )
    generated = generate_charging_candidate_patterns(request)
    assert not generated.patterns
    assert any(
        "power" in d.detail.lower() or "capacity" in d.detail.lower() for d in generated.diagnostics
    )


@pytest.mark.parametrize("peak", [None, 0, -1, 12, float("inf"), float("nan"), True, "30"])
def test_no_fallback_for_invalid_capacity_envelope(peak):
    pattern = _first(_request())
    session = pattern.sessions[0]
    piece = replace(session.power_trace[0], station_peak_power_kw=peak)
    session = replace(session, result=replace(session.result, effective_power_trace=(piece,)))
    _invalid(_selection((replace(pattern, sessions=(session,)),)))


def test_promoted_optional_partial_cannot_cover_mandatory_energy():
    request = _request(
        target_soc=0.9,
        mandatory=False,
        allow_partial=True,
        opportunity_window=TimeWindow(START, START + timedelta(minutes=5)),
    )
    pattern = _first(request)
    assert pattern.unserved_battery_energy_kwh == pytest.approx(32.75)
    assert solve_charging_selection(_selection((pattern,))).status is SelectionStatus.OPTIMAL
    mandatory = solve_charging_selection(_selection((pattern,), mandatory=True))
    assert mandatory.status is SelectionStatus.INFEASIBLE
    assert not mandatory.selected_patterns and not mandatory.has_feasible_incumbent


def test_mandatory_uses_only_complete_alternatives():
    generated = generate_charging_candidate_patterns(_request(mandatory=False, allow_partial=True))
    assert any(p.unserved_battery_energy_kwh > 0 for p in generated.patterns)
    result = solve_charging_selection(_selection(generated.patterns, mandatory=True))
    assert result.status is SelectionStatus.OPTIMAL
    assert result.selected_patterns[0].unserved_battery_energy_kwh == 0


@pytest.mark.parametrize(
    "owners",
    [
        (),
        (("obligation-1", "wrong"),),
        (("obligation-1", ""),),
        (("obligation-1", "vehicle-1"),) * 2,
        (("obligation-1", "vehicle-1"), ("obligation-1", "v2")),
    ],
)
def test_mandatory_requires_one_consistent_owner(owners):
    base = _selection((_first(_request()),), mandatory=True)
    _invalid(replace(base, obligation_owners=owners), SelectionDiagnosticCode.OBLIGATION_OWNER)


def test_duplicate_id_and_conflicting_source_declarations():
    first = _first(_request())
    base = _selection((first,), mandatory=True)
    _invalid(replace(base, mandatory_obligation_ids=("obligation-1",) * 2))
    second = _first(_request(target_soc=0.5))
    _invalid(replace(base, patterns=(first, second)), SelectionDiagnosticCode.INVALID_PATTERN)
    session = first.sessions[0]
    for changes in (
        {"target_soc": 0.8},
        {"target_soc": float("nan")},
        {"completion": ChargingCompletion.PARTIAL},
        {"requested_battery_energy_kwh": 11, "unserved_battery_energy_kwh": 1},
    ):
        changed = replace(session, result=replace(session.result, **changes))
        _invalid(
            replace(base, patterns=(replace(first, sessions=(changed,)),)),
            SelectionDiagnosticCode.INVALID_PATTERN,
        )


def test_zero_duration_inside_fixed_session_is_resource_free():
    pattern = next(
        p
        for p in generate_charging_candidate_patterns(_request(target_soc=0.2)).patterns
        if p.sessions[0].start > START
    )
    instant = pattern.sessions[0].start
    fixed = _fixed(
        vehicle_id=pattern.vehicle_id,
        start=instant - timedelta(seconds=1),
        end=instant + timedelta(seconds=1),
    )
    result = solve_charging_selection(_selection((pattern,), fixed=(fixed,), mandatory=True))
    assert result.status is SelectionStatus.OPTIMAL
    assert result.selected_patterns == (pattern,) and pattern.session_count == 0


def test_fixed_pair_exclusivity_and_within_slot_adjacency():
    first = _fixed(constant_power_kw=30)
    second = replace(first, session_id="other", vehicle_id="other")
    _invalid(_selection(fixed=(first, second)), SelectionDiagnosticCode.FIXED_SESSION_CONFLICT)
    adjacent = replace(second, start=first.end, end=first.end + timedelta(minutes=5))
    assert (
        solve_charging_selection(_selection(fixed=(first, adjacent), limit=30)).status
        is SelectionStatus.OPTIMAL
    )
    _invalid(
        _selection(fixed=(first, replace(adjacent, start=first.end - timedelta(microseconds=1)))),
        SelectionDiagnosticCode.FIXED_SESSION_CONFLICT,
    )
    _invalid(_selection(fixed=(first, first)), SelectionDiagnosticCode.DUPLICATE_FIXED_SESSION_ID)


def test_fixed_station_scope_and_cross_station_vehicle_conflict():
    first = _fixed()
    second = replace(first, session_id="second", station_id="station-2")
    base = _selection(fixed=(first, second))
    request = replace(
        base,
        station_capacities=(
            *base.station_capacities,
            replace(base.station_capacities[0], station_id="station-2"),
        ),
        fixed_connectors=(
            *base.fixed_connectors,
            replace(base.fixed_connectors[0], station_id="station-2"),
        ),
    )
    _invalid(request, SelectionDiagnosticCode.FIXED_SESSION_CONFLICT)
    independent = replace(request, fixed_sessions=(first, replace(second, vehicle_id="other")))
    assert solve_charging_selection(independent).status is SelectionStatus.OPTIMAL


def test_fixed_connector_snapshot_must_be_compatible_and_available():
    fixed = _fixed()
    base = _selection(fixed=(fixed,))
    connector = base.fixed_connectors[0]
    block = AvailabilityBlock(fixed.start, fixed.end, AvailabilityBlockCode.MAINTENANCE)
    for changes in (
        {"station_id": "other"},
        {"connector_id": ""},
        {"status": "closed"},
        {"rated_power_kw": 9},
        {"power_basis": PowerBasis.BATTERY_OUTPUT},
        {"connector_type": "other"},
        {"blocks": (block,)},
        {"available_windows": (TimeWindow(fixed.end, HORIZON.end),)},
    ):
        _invalid(replace(base, fixed_connectors=(replace(connector, **changes),)))
    _invalid(replace(base, fixed_connectors=()))
    _invalid(replace(base, fixed_sessions=(replace(fixed, connector_id=""),)))
    _invalid(
        replace(base, fixed_sessions=(replace(fixed, power_basis=PowerBasis.BATTERY_OUTPUT),)),
        SelectionDiagnosticCode.POWER_BASIS_MISMATCH,
    )


def test_profile_event_adjacency_and_fractional_watt_rounding():
    first = _fixed(constant_power_kw=10.0001)
    _invalid(
        _selection(fixed=(first,), limit=10.0009), SelectionDiagnosticCode.FIXED_SESSION_CONFLICT
    )
    assert (
        solve_charging_selection(_selection(fixed=(first,), limit=10.001)).status
        is SelectionStatus.OPTIMAL
    )
    split = START + timedelta(minutes=2)
    profile = (CapacityPowerInterval(START, split, 30), CapacityPowerInterval(split, first.end, 10))
    _invalid(_selection(fixed=(replace(first, power_profile=profile),)))
    first = replace(first, constant_power_kw=None, power_profile=profile)
    other = _fixed(
        session_id="other",
        vehicle_id="other",
        connector_id="other",
        start=split,
        constant_power_kw=20,
    )
    connector = _request().connectors[0]
    base = _selection(
        fixed=(first, other),
        limit=30,
        connectors=(connector, replace(connector, connector_id="other")),
    )
    assert solve_charging_selection(base).status is SelectionStatus.OPTIMAL
    _invalid(
        replace(
            base, fixed_sessions=(first, replace(other, start=split - timedelta(microseconds=1)))
        ),
        SelectionDiagnosticCode.FIXED_SESSION_CONFLICT,
    )


def test_candidate_and_fixed_peak_adjacency():
    pattern = _first(_request())
    end = pattern.sessions[0].end
    fixed = _fixed(start=end, end=end + timedelta(minutes=2), constant_power_kw=30)
    assert (
        solve_charging_selection(_selection((pattern,), fixed=(fixed,), limit=30)).status
        is SelectionStatus.OPTIMAL
    )
    overlapping = replace(fixed, start=end - timedelta(microseconds=1), connector_id="other")
    connector = replace(_request().connectors[0], connector_id="other")
    request = _selection((pattern,), fixed=(overlapping,), connectors=(connector,))
    assert solve_charging_selection(request).status is SelectionStatus.INFEASIBLE


@pytest.mark.parametrize(
    "power", [-1, True, None, "10", float("inf"), float("nan"), 1e308, 10**500]
)
def test_invalid_power_types_and_extremes(power):
    _invalid(_selection(limit=power))
    _invalid(_selection(fixed=(_fixed(constant_power_kw=power),)))


def test_aggregate_overflow_precedes_model_construction(monkeypatch):
    def forbidden():
        pytest.fail("model built before checking integer bounds")

    monkeypatch.setattr(selection_module.cp_model, "CpModel", forbidden)
    connectors = tuple(
        replace(_request().connectors[0], connector_id=str(i), rated_power_kw=4e15)
        for i in range(3)
    )
    fixed = tuple(
        _fixed(session_id=str(i), connector_id=str(i), vehicle_id=str(i), constant_power_kw=4e15)
        for i in range(3)
    )
    _invalid(
        _selection((_first(_request()),), fixed=fixed, connectors=connectors, limit=4e15),
        SelectionDiagnosticCode.INTEGER_OVERFLOW,
    )
    patterns = []
    for pattern in generate_charging_candidate_patterns(_request()).patterns:
        session = pattern.sessions[0]
        peak = replace(session.power_trace[0], station_peak_power_kw=3e15)
        session = replace(session, result=replace(session.result, effective_power_trace=(peak,)))
        patterns.append(replace(pattern, sessions=(session,)))
    _invalid(_selection(tuple(patterns), limit=4e15), SelectionDiagnosticCode.INTEGER_OVERFLOW)


def test_supported_integer_boundary_and_candidate_round_up():
    maximum_kw = (2**62 - 1) // 1000
    assert solve_charging_selection(_selection(limit=maximum_kw)).status is SelectionStatus.OPTIMAL
    _invalid(_selection(limit=maximum_kw + 1), SelectionDiagnosticCode.INTEGER_OVERFLOW)
    req = _request()
    station = replace(
        req.station, connectors=(replace(req.station.connectors[0], rated_power_kw=12.0001),)
    )
    pattern = _first(replace(req, station=station))
    assert (
        solve_charging_selection(_selection((pattern,), limit=12.0009)).status
        is SelectionStatus.INFEASIBLE
    )
    assert (
        solve_charging_selection(_selection((pattern,), limit=12.001)).status
        is SelectionStatus.OPTIMAL
    )


@pytest.mark.parametrize(
    "start",
    [
        START.replace(tzinfo=None),
        START.astimezone(timezone(timedelta(hours=5, minutes=30))),
        "08:00",
        None,
        HORIZON.end,
    ],
)
def test_invalid_timestamps_fail_closed_in_every_snapshot(start):
    fixed = _fixed()
    base = _selection(fixed=(fixed,))
    window = TimeWindow(start, HORIZON.end)
    station = replace(base.station_capacities[0], operating_windows=(HORIZON, window))
    connector = replace(base.fixed_connectors[0], available_windows=(HORIZON, window))
    segment = CapacityPowerInterval(start, fixed.end, 10)
    for change in (
        {"planning_horizon": window},
        {"station_capacities": (station,)},
        {"fixed_connectors": (connector,)},
        {"fixed_sessions": (replace(fixed, start=start),)},
        {"fixed_sessions": (replace(fixed, constant_power_kw=None, power_profile=(segment,)),)},
    ):
        _invalid(replace(base, **change), SelectionDiagnosticCode.INVALID_TIMESTAMP)


def test_candidate_trace_rejects_same_instant_with_nonzero_offset():
    pattern = _first(_request())
    session = pattern.sessions[0]
    offset = START.astimezone(timezone(timedelta(hours=-3)))
    piece = replace(session.power_trace[0], start=offset)
    for changed in (
        replace(session, start=offset),
        replace(session, result=replace(session.result, start=offset)),
        replace(session, result=replace(session.result, effective_power_trace=(piece,))),
    ):
        _invalid(
            _selection((replace(pattern, sessions=(changed,)),)),
            SelectionDiagnosticCode.INVALID_TIMESTAMP,
        )


def test_invalid_range_and_horizon_edges():
    base = _selection(fixed=(_fixed(end=HORIZON.end),))
    assert solve_charging_selection(base).status is SelectionStatus.OPTIMAL
    _invalid(replace(base, planning_horizon=TimeWindow(HORIZON.end, START)))
    _invalid(
        replace(base, planning_horizon=TimeWindow(START, START + timedelta(days=1, microseconds=1)))
    )
    for fixed in (
        _fixed(end=START),
        _fixed(start=START - timedelta(microseconds=1)),
        _fixed(end=HORIZON.end + timedelta(microseconds=1)),
    ):
        _invalid(replace(base, fixed_sessions=(fixed,)))
    end = datetime.max.replace(tzinfo=UTC)
    horizon = TimeWindow(end - timedelta(minutes=2), end)
    assert (
        solve_charging_selection(ChargingSelectionRequest((), horizon)).status
        is SelectionStatus.OPTIMAL
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"random_seed": 2**45},
        {"random_seed": 2**31},
        {"random_seed": -1},
        {"random_seed": False},
        {"random_seed": 1.5},
        {"max_time_seconds": 0},
        {"max_time_seconds": -1},
        {"max_time_seconds": True},
        {"max_time_seconds": "1"},
        {"max_time_seconds": float("nan")},
        {"max_time_seconds": float("inf")},
        {"max_time_seconds": 10**500},
        {"num_search_workers": 2},
        {"num_search_workers": True},
        {"num_search_workers": 1.0},
        {"log_search_progress": 1},
    ],
)
def test_invalid_solver_parameters_do_not_reach_cp_sat(changes, monkeypatch):
    monkeypatch.setattr(
        selection_module.cp_model, "CpModel", lambda: pytest.fail("invalid config reached model")
    )
    _invalid(replace(_selection(), solver=SelectionSolverConfig(**changes)))


def test_solver_seed_upper_boundary_and_runtime_unavailability(monkeypatch):
    request = replace(_selection(), solver=SelectionSolverConfig(random_seed=2**31 - 1))
    assert solve_charging_selection(request).status is SelectionStatus.OPTIMAL
    monkeypatch.setattr(selection_module, "cp_model", None)
    result = solve_charging_selection(request)
    assert result.status is SelectionStatus.SOLVER_UNAVAILABLE
    assert result.diagnostics[0].code is SelectionDiagnosticCode.SOLVER_UNAVAILABLE
    assert not result.has_feasible_incumbent


@pytest.mark.parametrize("status", ["UNKNOWN", "MODEL_INVALID", "FAILED", "FEASIBLE"])
def test_solver_status_and_failure_never_fabricate_incumbents(monkeypatch, status):
    cp = selection_module.cp_model
    original = cp.CpSolver.Solve

    def solve(self, model):
        if status == "FAILED":
            raise RuntimeError("solver failure")
        if status == "FEASIBLE":
            original(self, model)
        return getattr(cp, status)

    monkeypatch.setattr(cp.CpSolver, "Solve", solve)
    result = solve_charging_selection(_selection((_first(_request()),)))
    assert result.status is SelectionStatus(status)
    assert bool(result.selected_patterns) == result.has_feasible_incumbent == (status == "FEASIBLE")


def test_exact_station_limit_does_not_round_trip_through_efficiency():
    pattern = _first(_request(station_power_kw=21))
    assert pattern.sessions[0].power_trace[0].station_peak_power_kw == 21
    assert (
        solve_charging_selection(_selection((pattern,), limit=21)).status is SelectionStatus.OPTIMAL
    )


def test_one_shot_inputs_cannot_hide_fixed_load_or_blocks():
    fixed = _fixed(constant_power_kw=None)
    segment = CapacityPowerInterval(fixed.start, fixed.end, 30)
    _invalid(_selection(fixed=(replace(fixed, power_profile=iter((segment,))),), limit=10))
    connector = _request().connectors[0]
    block = AvailabilityBlock(START, HORIZON.end, AvailabilityBlockCode.MAINTENANCE)
    _invalid(_selection(fixed=(_fixed(),), connectors=(replace(connector, blocks=iter((block,))),)))
    _invalid(None)


def test_candidate_must_agree_with_fixed_connector_snapshot():
    pattern = _first(_request())
    end = pattern.sessions[0].end
    fixed = _fixed(start=end, end=HORIZON.end)
    connector = _request().connectors[0]
    block = AvailabilityBlock(START, end, AvailabilityBlockCode.MAINTENANCE)
    for changed in (
        replace(connector, rated_power_kw=12),
        replace(connector, blocks=(block,)),
        replace(connector, available_windows=(TimeWindow(end, HORIZON.end),)),
    ):
        _invalid(
            _selection((pattern,), fixed=(fixed,), connectors=(changed,)),
            SelectionDiagnosticCode.INVALID_PATTERN,
        )


def test_alternatives_cannot_change_vehicle_initial_soc_to_bypass_demand():
    request = _request()
    first = _first(request)
    full = _first(replace(request, vehicle=replace(request.vehicle, initial_soc=0.4)))
    _invalid(
        _selection((first, full), limit=0, mandatory=True), SelectionDiagnosticCode.INVALID_PATTERN
    )


def test_cross_snapshot_alternatives_are_invalid():
    request = _request()
    changed = replace(
        request, provenance=replace(request.provenance, availability_snapshot_id="another")
    )
    _invalid(
        _selection((_first(request), _first(changed))), SelectionDiagnosticCode.INVALID_PATTERN
    )


def test_malformed_generator_inputs_return_diagnostics():
    request = _request()
    for invalid in (
        _request(target_soc="3"),
        _request(existing_sessions=(_fixed(constant_power_kw="2"),)),
        replace(request, connectors=(replace(request.connectors[0], available_windows=(None,)),)),
    ):
        result = generate_charging_candidate_patterns(invalid)
        assert result.status.value == "INVALID_INPUT"
        assert not result.patterns and result.diagnostics
