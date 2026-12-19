from datetime import UTC, datetime, timedelta

import pytest
from app.charging import (
    ChargingAvailability,
    ChargingConnectorSpec,
    ChargingCurve,
    ChargingCurvePoint,
    ChargingDiagnosticCode,
    ChargingMode,
    ChargingModelConfig,
    ChargingSessionRequest,
    ChargingStationSpec,
    ChargingStatus,
    ChargingVehicleLimits,
    CurveFallbackPolicy,
    PowerBasis,
    TimeWindow,
    simulate_charging_session,
)

START = datetime(2025, 1, 1, 8, 0, tzinfo=UTC)


def _curve(mode: ChargingMode = ChargingMode.AC) -> ChargingCurve:
    return ChargingCurve(
        mode=mode,
        points=(
            ChargingCurvePoint(0.0, 50.0),
            ChargingCurvePoint(0.8, 50.0),
            ChargingCurvePoint(1.0, 25.0),
        ),
        source="test curve",
        model_version="test-curve-v1",
    )


def _request(
    *,
    mode: ChargingMode = ChargingMode.AC,
    target_soc: float = 0.4,
    latest_end: datetime | None = None,
    curve: ChargingCurve | None = None,
    connector_power_kw: float = 30.0,
    station_power_kw: float | None = 40.0,
    efficiency: float = 0.9,
    vehicle_battery_limit_kw: float | None = 40.0,
    vehicle_interface_limit_kw: float | None = 35.0,
    connector_type: str = "type2",
    supported_types: frozenset[str] = frozenset({"type2"}),
) -> ChargingSessionRequest:
    connector = ChargingConnectorSpec(
        station_id="station-1",
        connector_id="connector-1",
        connector_type=connector_type,
        mode=mode,
        rated_power_kw=connector_power_kw,
        power_basis=PowerBasis.GRID_INPUT if mode is ChargingMode.AC else PowerBasis.BATTERY_OUTPUT,
        efficiency=efficiency,
    )
    return ChargingSessionRequest(
        vehicle=ChargingVehicleLimits(
            vehicle_id="vehicle-1",
            usable_capacity_kwh=50.0,
            initial_soc=0.2,
            maximum_battery_charge_power_kw=vehicle_battery_limit_kw,
            compatible_connector_types=supported_types,
            supported_modes=frozenset({mode}),
            max_ac_input_power_kw=vehicle_interface_limit_kw if mode is ChargingMode.AC else None,
            max_dc_input_power_kw=vehicle_interface_limit_kw if mode is ChargingMode.DC else None,
            charging_curve=curve if curve is not None else _curve(mode),
        ),
        station=ChargingStationSpec(
            station_id="station-1",
            status="active",
            shared_power_limit_kw=station_power_kw,
            shared_power_basis=PowerBasis.GRID_INPUT
            if mode is ChargingMode.AC
            else PowerBasis.BATTERY_OUTPUT,
            operating_windows=(TimeWindow(START, START + timedelta(hours=4)),),
            connectors=(connector,),
        ),
        connector_id="connector-1",
        requested_start=START,
        latest_end=latest_end or START + timedelta(hours=2),
        target_soc=target_soc,
    )


def test_zero_energy_request_is_complete_without_power_consumption() -> None:
    result = simulate_charging_session(_request(target_soc=0.2))

    assert result.status is ChargingStatus.COMPLETE
    assert result.battery_stored_energy_kwh == 0.0
    assert result.station_delivered_energy_kwh == 0.0
    assert result.duration_s == 0.0
    assert ChargingDiagnosticCode.ALREADY_AT_TARGET in {d.code for d in result.diagnostics}


def test_exact_target_and_energy_accounting_are_consistent() -> None:
    result = simulate_charging_session(_request(target_soc=0.4))

    assert result.status is ChargingStatus.COMPLETE
    assert result.final_soc == pytest.approx(0.4, abs=1e-12)
    assert result.requested_battery_energy_kwh == pytest.approx(10.0)
    assert result.battery_stored_energy_kwh == pytest.approx(10.0)
    assert result.unserved_battery_energy_kwh == pytest.approx(0.0)
    assert result.station_delivered_energy_kwh == pytest.approx(10.0 / 0.9)
    assert result.station_delivered_energy_kwh == pytest.approx(
        result.battery_stored_energy_kwh + result.charging_loss_kwh
    )
    assert result.grid_energy_kwh == result.station_delivered_energy_kwh


def test_partial_session_reports_unserved_energy_and_is_infeasible() -> None:
    result = simulate_charging_session(
        _request(target_soc=0.8, latest_end=START + timedelta(minutes=5))
    )

    assert result.status is ChargingStatus.PARTIAL
    assert result.feasibility.value == "INFEASIBLE"
    assert result.battery_stored_energy_kwh > 0
    assert result.unserved_battery_energy_kwh > 0
    assert result.requested_battery_energy_kwh == pytest.approx(
        result.battery_stored_energy_kwh + result.unserved_battery_energy_kwh
    )


def test_effective_power_is_minimum_of_all_limits() -> None:
    result = simulate_charging_session(
        _request(
            connector_power_kw=30.0,
            station_power_kw=20.0,
            efficiency=0.9,
            vehicle_battery_limit_kw=15.0,
            vehicle_interface_limit_kw=35.0,
        )
    )

    assert result.status is ChargingStatus.COMPLETE
    assert result.effective_power_trace[0].battery_power_kw == pytest.approx(15.0)
    assert "battery_acceptance" in result.effective_power_trace[0].limiting_factors


def test_ac_and_dc_use_explicit_power_boundaries() -> None:
    ac = simulate_charging_session(_request(mode=ChargingMode.AC, target_soc=0.3))
    dc = simulate_charging_session(
        _request(
            mode=ChargingMode.DC,
            target_soc=0.3,
            connector_power_kw=30.0,
            station_power_kw=30.0,
            efficiency=1.0,
        )
    )

    assert ac.status is ChargingStatus.COMPLETE
    assert dc.status is ChargingStatus.COMPLETE
    assert ac.station_delivered_energy_kwh > ac.battery_stored_energy_kwh
    assert dc.station_delivered_energy_kwh == pytest.approx(dc.battery_stored_energy_kwh)
    assert ac.effective_power_trace[0].battery_power_kw == pytest.approx(27.0)
    assert dc.effective_power_trace[0].battery_power_kw == pytest.approx(30.0)


def test_curve_transition_is_simulated_as_multiple_piecewise_intervals() -> None:
    result = simulate_charging_session(
        _request(
            target_soc=0.9,
            connector_power_kw=100.0,
            station_power_kw=100.0,
            efficiency=1.0,
            vehicle_battery_limit_kw=100.0,
            vehicle_interface_limit_kw=100.0,
        )
    )

    assert result.status is ChargingStatus.COMPLETE
    assert len(result.effective_power_trace) >= 2
    assert (
        result.effective_power_trace[0].battery_power_kw
        > result.effective_power_trace[-1].battery_power_kw
    )
    assert result.final_soc == pytest.approx(0.9, abs=1e-12)


def test_invalid_soc_and_target_return_invalid_input() -> None:
    invalid_initial = _request()
    invalid_initial = ChargingSessionRequest(
        vehicle=ChargingVehicleLimits(
            vehicle_id=invalid_initial.vehicle.vehicle_id,
            usable_capacity_kwh=invalid_initial.vehicle.usable_capacity_kwh,
            initial_soc=1.1,
            maximum_battery_charge_power_kw=invalid_initial.vehicle.maximum_battery_charge_power_kw,
            compatible_connector_types=invalid_initial.vehicle.compatible_connector_types,
            supported_modes=invalid_initial.vehicle.supported_modes,
            max_ac_input_power_kw=invalid_initial.vehicle.max_ac_input_power_kw,
            max_dc_input_power_kw=invalid_initial.vehicle.max_dc_input_power_kw,
            charging_curve=invalid_initial.vehicle.charging_curve,
        ),
        station=invalid_initial.station,
        connector_id=invalid_initial.connector_id,
        requested_start=invalid_initial.requested_start,
        latest_end=invalid_initial.latest_end,
        target_soc=invalid_initial.target_soc,
    )
    result = simulate_charging_session(invalid_initial)
    assert result.status is ChargingStatus.INVALID_INPUT
    assert result.validity.value == "INVALID"

    assert (
        simulate_charging_session(_request(target_soc=1.1)).status is ChargingStatus.INVALID_INPUT
    )


def test_incompatible_connector_is_valid_but_infeasible() -> None:
    result = simulate_charging_session(
        _request(connector_type="ccs", supported_types=frozenset({"type2"}))
    )

    assert result.status is ChargingStatus.INFEASIBLE
    assert result.validity.value == "VALID"
    assert result.availability is ChargingAvailability.AVAILABLE
    assert ChargingDiagnosticCode.INCOMPATIBLE_CONNECTOR in {d.code for d in result.diagnostics}


def test_missing_curve_is_unavailable_and_fallback_is_not_implicit() -> None:
    request = _request(curve=None)
    request = ChargingSessionRequest(
        vehicle=ChargingVehicleLimits(
            vehicle_id=request.vehicle.vehicle_id,
            usable_capacity_kwh=request.vehicle.usable_capacity_kwh,
            initial_soc=request.vehicle.initial_soc,
            maximum_battery_charge_power_kw=request.vehicle.maximum_battery_charge_power_kw,
            compatible_connector_types=request.vehicle.compatible_connector_types,
            supported_modes=request.vehicle.supported_modes,
            max_ac_input_power_kw=request.vehicle.max_ac_input_power_kw,
            max_dc_input_power_kw=request.vehicle.max_dc_input_power_kw,
            charging_curve=None,
        ),
        station=request.station,
        connector_id=request.connector_id,
        requested_start=request.requested_start,
        latest_end=request.latest_end,
        target_soc=request.target_soc,
    )
    result = simulate_charging_session(request)
    assert result.status is ChargingStatus.UNAVAILABLE
    assert ChargingDiagnosticCode.MISSING_CHARGING_CURVE in {d.code for d in result.diagnostics}


def test_station_or_connector_unavailability_is_not_invalid_input() -> None:
    request = _request()
    unavailable_station = ChargingStationSpec(
        station_id=request.station.station_id,
        status="offline",
        shared_power_limit_kw=request.station.shared_power_limit_kw,
        shared_power_basis=request.station.shared_power_basis,
        operating_windows=request.station.operating_windows,
        connectors=request.station.connectors,
    )
    result = simulate_charging_session(
        ChargingSessionRequest(
            vehicle=request.vehicle,
            station=unavailable_station,
            connector_id=request.connector_id,
            requested_start=request.requested_start,
            latest_end=request.latest_end,
            target_soc=request.target_soc,
        )
    )
    assert result.status is ChargingStatus.UNAVAILABLE


def test_invalid_curve_and_missing_station_limit_are_distinguished() -> None:
    invalid_curve = ChargingCurve(
        mode=ChargingMode.AC,
        points=(ChargingCurvePoint(0.0, 10.0), ChargingCurvePoint(0.0, 20.0)),
        source="test",
        model_version="v1",
    )
    assert (
        simulate_charging_session(_request(curve=invalid_curve)).status
        is ChargingStatus.INVALID_INPUT
    )
    assert (
        simulate_charging_session(_request(station_power_kw=None)).status
        is ChargingStatus.UNAVAILABLE
    )


def test_malformed_enabled_fallback_is_invalid_not_unavailable() -> None:
    request = _request(curve=None)
    request = ChargingSessionRequest(
        vehicle=ChargingVehicleLimits(
            vehicle_id=request.vehicle.vehicle_id,
            usable_capacity_kwh=request.vehicle.usable_capacity_kwh,
            initial_soc=request.vehicle.initial_soc,
            maximum_battery_charge_power_kw=request.vehicle.maximum_battery_charge_power_kw,
            compatible_connector_types=request.vehicle.compatible_connector_types,
            supported_modes=request.vehicle.supported_modes,
            max_ac_input_power_kw=request.vehicle.max_ac_input_power_kw,
            charging_curve=None,
        ),
        station=request.station,
        connector_id=request.connector_id,
        requested_start=request.requested_start,
        latest_end=request.latest_end,
        target_soc=request.target_soc,
        curve_fallback_policy=CurveFallbackPolicy(
            enabled=True, constant_power_kw=0.0, source="", justification=""
        ),
    )
    assert simulate_charging_session(request).status is ChargingStatus.INVALID_INPUT


def test_explicit_fallback_records_assumption_and_completes() -> None:
    request = _request(curve=None)
    request = ChargingSessionRequest(
        vehicle=ChargingVehicleLimits(
            vehicle_id=request.vehicle.vehicle_id,
            usable_capacity_kwh=request.vehicle.usable_capacity_kwh,
            initial_soc=request.vehicle.initial_soc,
            maximum_battery_charge_power_kw=request.vehicle.maximum_battery_charge_power_kw,
            compatible_connector_types=request.vehicle.compatible_connector_types,
            supported_modes=request.vehicle.supported_modes,
            max_ac_input_power_kw=request.vehicle.max_ac_input_power_kw,
            charging_curve=None,
        ),
        station=request.station,
        connector_id=request.connector_id,
        requested_start=request.requested_start,
        latest_end=request.latest_end,
        target_soc=request.target_soc,
        curve_fallback_policy=CurveFallbackPolicy(
            enabled=True,
            constant_power_kw=20.0,
            source="test configuration",
            justification="deterministic test fallback",
        ),
    )
    result = simulate_charging_session(request)

    assert result.status is ChargingStatus.COMPLETE
    assert result.curve_source == "test configuration"
    assert result.assumptions == (
        "curve fallback: test configuration; deterministic test fallback",
    )


def test_tolerance_cannot_create_false_complete_feasibility() -> None:
    result = simulate_charging_session(
        _request(target_soc=0.4, latest_end=START + timedelta(seconds=1333.3332)),
        ChargingModelConfig(soc_tolerance=1e-6, energy_tolerance_kwh=1e-6),
    )

    assert result.status is ChargingStatus.PARTIAL
    assert result.unserved_battery_energy_kwh > 0.0


def test_non_monotone_curve_is_rejected_by_contract() -> None:
    curve = ChargingCurve(
        mode=ChargingMode.AC,
        points=(
            ChargingCurvePoint(0.0, 20.0),
            ChargingCurvePoint(0.5, 40.0),
            ChargingCurvePoint(1.0, 10.0),
        ),
        source="test",
        model_version="v1",
    )

    result = simulate_charging_session(_request(curve=curve))
    assert result.status is ChargingStatus.INVALID_INPUT


def test_deterministic_repeated_simulation() -> None:
    request = _request(target_soc=0.9)
    first = simulate_charging_session(request)
    second = simulate_charging_session(request)

    assert first == second


@pytest.mark.parametrize(
    "mode,basis,efficiency",
    [
        (ChargingMode.AC, PowerBasis.GRID_INPUT, 0.9),
        (ChargingMode.DC, PowerBasis.GRID_INPUT, 0.9),
        (ChargingMode.DC, PowerBasis.BATTERY_OUTPUT, 1.0),
    ],
)
@pytest.mark.parametrize("partial", [False, True])
def test_taper_peak_is_distinct_from_integrated_energy(mode, basis, efficiency, partial):
    from dataclasses import replace
    from math import log

    curve = replace(
        _curve(mode),
        points=(
            ChargingCurvePoint(0, 27),
            ChargingCurvePoint(0.2, 27),
            ChargingCurvePoint(0.4, 10),
            ChargingCurvePoint(1, 10),
        ),
    )
    request = _request(
        mode=mode,
        curve=curve,
        efficiency=efficiency,
        latest_end=START + timedelta(minutes=5 if partial else 60),
    )
    connector = replace(request.station.connectors[0], power_basis=basis)
    station = replace(request.station, shared_power_basis=basis, connectors=(connector,))
    result = simulate_charging_session(replace(request, station=station))
    assert result.status is (ChargingStatus.PARTIAL if partial else ChargingStatus.COMPLETE)
    (piece,) = result.effective_power_trace
    assert piece.station_peak_power_kw == pytest.approx(27 / efficiency)
    assert piece.station_power_kw < piece.station_peak_power_kw
    assert result.duration_s == pytest.approx(
        300 if partial else 3600 * 50 * log(27 / 10) / 85, abs=1e-6
    )
    assert result.battery_stored_energy_kwh == pytest.approx(50 * (result.final_soc - 0.2))
    assert result.station_delivered_energy_kwh == pytest.approx(
        result.battery_stored_energy_kwh / efficiency
    )
    assert piece.station_power_kw * result.duration_s / 3600 == pytest.approx(
        result.grid_energy_kwh
    )
    assert result.charging_loss_kwh == pytest.approx(
        result.grid_energy_kwh - result.battery_stored_energy_kwh
    )
    assert result.unserved_battery_energy_kwh + result.battery_stored_energy_kwh == pytest.approx(
        10
    )


@pytest.mark.parametrize(
    "connector,station,interface,battery,expected",
    [
        (20, 40, 35, 40, 20),
        (30, 22, 35, 40, 22),
        (30, 40, 17, 40, 17),
        (30, 40, 35, 9, 10),
    ],
)
def test_flat_peak_respects_all_power_boundaries(connector, station, interface, battery, expected):
    result = simulate_charging_session(
        _request(
            connector_power_kw=connector,
            station_power_kw=station,
            vehicle_interface_limit_kw=interface,
            vehicle_battery_limit_kw=battery,
        )
    )
    (piece,) = result.effective_power_trace
    assert piece.station_peak_power_kw == pytest.approx(expected)
    assert piece.station_power_kw == pytest.approx(expected)


def test_piece_peaks_follow_cap_crossing_and_actual_soc():
    curve = ChargingCurve(
        ChargingMode.AC,
        (
            ChargingCurvePoint(0, 40),
            ChargingCurvePoint(0.2, 40),
            ChargingCurvePoint(0.4, 20),
            ChargingCurvePoint(1, 10),
        ),
        "test",
        "transition",
    )
    result = simulate_charging_session(_request(curve=curve, target_soc=0.5, efficiency=1))
    first, second, third = result.effective_power_trace
    assert first.end == second.start and second.end == third.start
    assert first.soc_after == pytest.approx(0.3)
    assert [p.station_peak_power_kw for p in (first, second, third)] == pytest.approx([30, 30, 20])
    assert second.station_power_kw < second.station_peak_power_kw
