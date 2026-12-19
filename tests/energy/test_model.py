from dataclasses import replace

import pytest
from app.energy import (
    BatteryParameters,
    DriveCyclePoint,
    InputProvenance,
    SimulationInputs,
    SimulationStatus,
    VehiclePhysicalParameters,
    simulate_drive_cycle,
    simulate_drive_cycle_safe,
)

PROVENANCE = InputProvenance(
    vehicle_parameter_source="test fixture",
    route_profile_source="test drive cycle",
    measured_inputs=(),
    estimated_inputs=("vehicle physical parameters",),
    fallback_assumptions=("constant midpoint grade per interval",),
    uncertainty_indicators=("synthetic test data",),
)


def vehicle(**changes: float) -> VehiclePhysicalParameters:
    base = VehiclePhysicalParameters(
        curb_mass_kg=1_600.0,
        frontal_area_m2=2.4,
        drag_coefficient=0.29,
        rolling_resistance_coefficient=0.01,
        drivetrain_efficiency=0.92,
        regenerative_efficiency=0.70,
        max_regen_power_kw=50.0,
        max_battery_charge_power_kw=40.0,
        auxiliary_power_kw=1.2,
    )
    return replace(base, **changes)


def inputs(
    cycle: tuple[DriveCyclePoint, ...],
    *,
    vehicle_parameters: VehiclePhysicalParameters | None = None,
    payload_mass_kg: float = 100.0,
    initial_soc: float = 0.8,
    minimum_reserve_soc: float = 0.2,
) -> SimulationInputs:
    return SimulationInputs(
        vehicle=vehicle_parameters or vehicle(),
        payload_mass_kg=payload_mass_kg,
        battery=BatteryParameters(20.0, initial_soc, minimum_reserve_soc),
        drive_cycle=cycle,
        provenance=PROVENANCE,
    )


def steady_cycle(*, grade: float = 0.0, wind: float = 0.0) -> tuple[DriveCyclePoint, ...]:
    return (
        DriveCyclePoint(0.0, 20.0, grade, wind),
        DriveCyclePoint(10.0, 20.0, grade, wind),
    )


def acceleration_cycle() -> tuple[DriveCyclePoint, ...]:
    return (
        DriveCyclePoint(0.0, 0.0),
        DriveCyclePoint(10.0, 20.0),
    )


def test_payload_increases_rolling_force() -> None:
    empty = simulate_drive_cycle(inputs(steady_cycle(), payload_mass_kg=0.0))
    loaded = simulate_drive_cycle(inputs(steady_cycle(), payload_mass_kg=500.0))

    assert loaded.intervals[0].rolling_force_n > empty.intervals[0].rolling_force_n


@pytest.mark.parametrize("drag_coefficient", [0.1, 0.3, 0.6])
def test_drag_is_non_decreasing_with_drag_coefficient(drag_coefficient: float) -> None:
    result = simulate_drive_cycle(
        inputs(
            steady_cycle(wind=-5.0), vehicle_parameters=vehicle(drag_coefficient=drag_coefficient)
        )
    )

    assert result.intervals[0].aerodynamic_force_n >= 0.0


def test_frontal_area_increase_cannot_reduce_drag() -> None:
    narrow = simulate_drive_cycle(
        inputs(steady_cycle(), vehicle_parameters=vehicle(frontal_area_m2=2.0))
    )
    wide = simulate_drive_cycle(
        inputs(steady_cycle(), vehicle_parameters=vehicle(frontal_area_m2=3.0))
    )

    assert wide.intervals[0].aerodynamic_force_n > narrow.intervals[0].aerodynamic_force_n


def test_uphill_grade_increases_propulsion_energy() -> None:
    level = simulate_drive_cycle(inputs(steady_cycle(grade=0.0)))
    uphill = simulate_drive_cycle(inputs(steady_cycle(grade=0.08)))

    assert uphill.propulsion_energy_kwh > level.propulsion_energy_kwh


def test_downhill_regeneration_is_bounded_and_friction_is_dissipated() -> None:
    result = simulate_drive_cycle(inputs(steady_cycle(grade=-0.12)))
    interval = result.intervals[0]

    assert interval.regenerative_energy_kwh <= 40.0 * 10.0 / 3600.0 + 1e-12
    assert interval.regenerative_energy_kwh >= 0.0
    assert interval.friction_braking_energy_kwh >= 0.0


def test_regeneration_cannot_create_energy_when_battery_is_full() -> None:
    result = simulate_drive_cycle(
        inputs(
            steady_cycle(grade=-0.12),
            initial_soc=1.0,
            minimum_reserve_soc=0.2,
            vehicle_parameters=vehicle(auxiliary_power_kw=0.0),
        )
    )

    assert result.regenerative_energy_kwh == pytest.approx(0.0)
    assert result.final_soc == pytest.approx(1.0)


def test_auxiliary_load_consumes_energy_even_when_wheel_power_is_zero() -> None:
    cycle = (DriveCyclePoint(0.0, 0.0), DriveCyclePoint(10.0, 0.0))
    result = simulate_drive_cycle(inputs(cycle))

    assert result.auxiliary_energy_kwh == pytest.approx(1.2 * 10.0 / 3600.0)
    assert result.net_battery_energy_kwh > 0.0
    assert result.requested_battery_discharge_energy_kwh == pytest.approx(
        result.auxiliary_energy_kwh
    )
    assert result.actual_battery_energy_supplied_kwh == pytest.approx(result.auxiliary_energy_kwh)
    assert result.unserved_battery_energy_kwh == pytest.approx(0.0)


def test_multi_interval_energy_accounting_and_deficit_accumulate() -> None:
    cycle = (
        DriveCyclePoint(0.0, 0.0),
        DriveCyclePoint(3_600.0, 0.0),
        DriveCyclePoint(7_200.0, 0.0),
    )
    result = simulate_drive_cycle(
        inputs(
            cycle,
            initial_soc=0.05,
            minimum_reserve_soc=0.0,
            vehicle_parameters=vehicle(auxiliary_power_kw=2.0),
        )
    )

    assert [interval.unserved_battery_energy_kwh for interval in result.intervals] == pytest.approx(
        [1.0, 2.0]
    )
    assert result.requested_battery_discharge_energy_kwh == pytest.approx(4.0)
    assert result.actual_battery_energy_supplied_kwh == pytest.approx(1.0)
    assert result.unserved_battery_energy_kwh == pytest.approx(3.0)
    assert result.energy_deficit_kwh == pytest.approx(result.unserved_battery_energy_kwh)
    assert result.final_stored_energy_kwh == pytest.approx(0.0)
    assert result.intervals[0].battery_energy_delta_kwh == pytest.approx(1.0)
    assert result.intervals[0].requested_net_battery_energy_delta_kwh == pytest.approx(2.0)
    assert result.feasible is False


def test_deficit_followed_by_regeneration_remains_infeasible_and_reconciles() -> None:
    cycle = (
        DriveCyclePoint(0.0, 0.0),
        DriveCyclePoint(3_600.0, 0.0),
        DriveCyclePoint(3_700.0, 10.0, -0.2),
    )
    result = simulate_drive_cycle(
        inputs(
            cycle,
            initial_soc=0.05,
            minimum_reserve_soc=0.0,
            vehicle_parameters=vehicle(auxiliary_power_kw=2.0),
        )
    )

    assert result.unserved_battery_energy_kwh > 0.0
    assert result.regenerative_energy_kwh > 0.0
    assert result.feasible is False
    assert result.final_stored_energy_kwh == pytest.approx(
        result.initial_soc * 20.0
        - result.actual_battery_energy_supplied_kwh
        + result.regenerative_energy_kwh
    )


def test_reserve_violation_is_reported() -> None:
    cycle = (DriveCyclePoint(0.0, 0.0), DriveCyclePoint(3_600.0, 0.0))
    result = simulate_drive_cycle(
        inputs(
            cycle,
            initial_soc=0.3,
            minimum_reserve_soc=0.2,
            vehicle_parameters=vehicle(auxiliary_power_kw=10.0),
        )
    )

    assert result.feasible is False
    assert result.first_reserve_violation_interval == 0
    assert result.minimum_soc < 0.2
    assert result.energy_deficit_kwh == pytest.approx(4.0)


def test_energy_deficit_is_infeasible_even_with_zero_reserve() -> None:
    cycle = (DriveCyclePoint(0.0, 0.0), DriveCyclePoint(3_600.0, 0.0))
    result = simulate_drive_cycle(
        inputs(
            cycle,
            initial_soc=0.1,
            minimum_reserve_soc=0.0,
            vehicle_parameters=vehicle(auxiliary_power_kw=3.0),
        )
    )

    assert result.energy_deficit_kwh == pytest.approx(1.0)
    assert result.feasible is False
    assert result.violation_statuses == (SimulationStatus.ENERGY_DEFICIT,)
    assert result.final_soc == pytest.approx(0.0)


def test_energy_deficit_and_reserve_violation_are_separate_diagnostics() -> None:
    cycle = (DriveCyclePoint(0.0, 0.0), DriveCyclePoint(3_600.0, 0.0))
    result = simulate_drive_cycle(
        inputs(
            cycle,
            initial_soc=0.3,
            minimum_reserve_soc=0.2,
            vehicle_parameters=vehicle(auxiliary_power_kw=10.0),
        )
    )

    assert result.energy_deficit_kwh == pytest.approx(4.0)
    assert result.violation_statuses == (
        SimulationStatus.ENERGY_DEFICIT,
        SimulationStatus.ENERGY_RESERVE_VIOLATION,
    )


def test_exact_battery_energy_boundary_has_no_unmet_demand() -> None:
    cycle = (DriveCyclePoint(0.0, 0.0), DriveCyclePoint(3_600.0, 0.0))
    result = simulate_drive_cycle(
        inputs(
            cycle,
            initial_soc=0.2,
            minimum_reserve_soc=0.0,
            vehicle_parameters=vehicle(auxiliary_power_kw=4.0),
        )
    )

    assert result.energy_deficit_kwh == pytest.approx(0.0)
    assert result.final_soc == pytest.approx(0.0)
    assert result.feasible is True


def test_reserve_violation_can_occur_without_energy_deficit() -> None:
    cycle = (DriveCyclePoint(0.0, 0.0), DriveCyclePoint(3_600.0, 0.0))
    result = simulate_drive_cycle(
        inputs(
            cycle,
            initial_soc=0.3,
            minimum_reserve_soc=0.2,
            vehicle_parameters=vehicle(auxiliary_power_kw=3.0),
        )
    )

    assert result.energy_deficit_kwh == pytest.approx(0.0)
    assert result.violation_statuses == (SimulationStatus.ENERGY_RESERVE_VIOLATION,)
    assert result.feasible is False


def test_initial_soc_below_reserve_is_infeasible() -> None:
    result = simulate_drive_cycle(
        inputs(
            steady_cycle(),
            initial_soc=0.1,
            minimum_reserve_soc=0.2,
            vehicle_parameters=vehicle(auxiliary_power_kw=0.0),
        )
    )

    assert result.feasible is False
    assert result.first_reserve_violation_interval == 0
    assert result.minimum_soc < 0.1


def test_invalid_inputs_are_rejected() -> None:
    with pytest.raises(ValueError, match="curb_mass_kg"):
        vehicle(curb_mass_kg=-1.0)
    with pytest.raises(ValueError, match="timestamps"):
        inputs((DriveCyclePoint(1.0, 1.0), DriveCyclePoint(1.0, 2.0)))
    with pytest.raises(ValueError, match="usable_capacity_kwh"):
        BatteryParameters(0.0, 0.5, 0.2)
    with pytest.raises(ValueError, match="max_motor_mechanical_power_kw"):
        vehicle(max_motor_mechanical_power_kw=-1.0)
    with pytest.raises(ValueError, match="max_battery_discharge_power_kw"):
        vehicle(max_battery_discharge_power_kw=-1.0)


def test_safe_boundary_returns_typed_invalid_input_result() -> None:
    result = simulate_drive_cycle_safe(None)

    assert result.status is SimulationStatus.INVALID_INPUT
    assert result.feasible is False
    assert result.input_error is not None


def test_identical_inputs_are_deterministic_and_accounting_is_consistent() -> None:
    first = simulate_drive_cycle(inputs(steady_cycle(grade=-0.03)))
    second = simulate_drive_cycle(inputs(steady_cycle(grade=-0.03)))

    assert first == second
    assert first.net_battery_energy_kwh == pytest.approx(
        first.propulsion_energy_kwh + first.auxiliary_energy_kwh - first.regenerative_energy_kwh
    )
    assert first.final_soc == pytest.approx(first.initial_soc - first.net_battery_energy_kwh / 20.0)


def test_relative_air_speed_reflects_along_route_wind_direction() -> None:
    headwind = simulate_drive_cycle(inputs(steady_cycle(wind=-5.0)))
    tailwind = simulate_drive_cycle(inputs(steady_cycle(wind=5.0)))

    assert headwind.intervals[0].relative_air_speed_m_s == pytest.approx(25.0)
    assert tailwind.intervals[0].relative_air_speed_m_s == pytest.approx(15.0)
    assert headwind.intervals[0].aerodynamic_force_n > tailwind.intervals[0].aerodynamic_force_n


def test_motor_power_limit_below_equal_and_above_requested_power() -> None:
    baseline = simulate_drive_cycle(inputs(acceleration_cycle()))
    requested = baseline.intervals[0].requested_motor_power_kw

    below = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_motor_mechanical_power_kw=requested - 1e-3),
        )
    )
    equal = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_motor_mechanical_power_kw=requested),
        )
    )
    above = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_motor_mechanical_power_kw=requested + 1e-3),
        )
    )

    assert below.status is SimulationStatus.MOTOR_POWER_VIOLATION
    assert below.power_violations[0].shortfall_kw == pytest.approx(1e-3)
    assert equal.status is SimulationStatus.ENERGY_FEASIBLE
    assert equal.intervals[0].motor_power_shortfall_kw == pytest.approx(0.0)
    assert above.status is SimulationStatus.ENERGY_FEASIBLE


def test_battery_discharge_limit_below_equal_and_above_requested_power() -> None:
    baseline = simulate_drive_cycle(inputs(acceleration_cycle()))
    requested = baseline.intervals[0].requested_battery_discharge_power_kw

    below = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_battery_discharge_power_kw=requested - 1e-3),
        )
    )
    equal = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_battery_discharge_power_kw=requested),
        )
    )
    above = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_battery_discharge_power_kw=requested + 1e-3),
        )
    )

    assert below.status is SimulationStatus.BATTERY_POWER_VIOLATION
    assert below.power_violations[0].shortfall_kw == pytest.approx(1e-3)
    assert equal.status is SimulationStatus.ENERGY_FEASIBLE
    assert equal.intervals[0].battery_power_shortfall_kw == pytest.approx(0.0)
    assert above.status is SimulationStatus.ENERGY_FEASIBLE


def test_motor_feasible_battery_infeasible() -> None:
    result = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_battery_discharge_power_kw=1.0),
        )
    )

    assert result.status is SimulationStatus.BATTERY_POWER_VIOLATION
    assert result.violation_statuses == (SimulationStatus.BATTERY_POWER_VIOLATION,)
    assert all(violation.limit_type == "battery_discharge" for violation in result.power_violations)


def test_battery_feasible_motor_infeasible() -> None:
    result = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_motor_mechanical_power_kw=1.0),
        )
    )

    assert result.status is SimulationStatus.MOTOR_POWER_VIOLATION
    assert result.violation_statuses == (SimulationStatus.MOTOR_POWER_VIOLATION,)
    assert all(
        violation.limit_type == "motor_mechanical_output_wheel_side"
        for violation in result.power_violations
    )


def test_both_power_limits_and_reserve_are_preserved_as_diagnostics() -> None:
    result = simulate_drive_cycle(
        inputs(
            (DriveCyclePoint(0.0, 0.0), DriveCyclePoint(3_600.0, 20.0)),
            initial_soc=0.21,
            vehicle_parameters=vehicle(
                max_motor_mechanical_power_kw=1.0,
                max_battery_discharge_power_kw=1.0,
                auxiliary_power_kw=10.0,
            ),
        )
    )

    assert result.status is SimulationStatus.MOTOR_POWER_VIOLATION
    assert result.violation_statuses == (
        SimulationStatus.MOTOR_POWER_VIOLATION,
        SimulationStatus.BATTERY_POWER_VIOLATION,
        SimulationStatus.ENERGY_DEFICIT,
        SimulationStatus.ENERGY_RESERVE_VIOLATION,
    )
    assert len(result.power_violations) == 2
    assert result.feasible is False


def test_high_grade_and_acceleration_report_requested_power_without_clipping() -> None:
    result = simulate_drive_cycle(
        inputs(
            (DriveCyclePoint(0.0, 0.0, 0.20), DriveCyclePoint(5.0, 25.0, 0.20)),
            vehicle_parameters=vehicle(max_motor_mechanical_power_kw=5.0),
        )
    )
    interval = result.intervals[0]

    assert interval.requested_motor_power_kw > interval.available_motor_power_kw
    assert interval.propulsion_energy_kwh > 0.0
    assert interval.motor_power_shortfall_kw > 0.0


def test_auxiliary_load_can_cause_battery_power_violation_at_zero_speed() -> None:
    cycle = (DriveCyclePoint(0.0, 0.0), DriveCyclePoint(10.0, 0.0))
    result = simulate_drive_cycle(
        inputs(
            cycle,
            vehicle_parameters=vehicle(auxiliary_power_kw=10.0, max_battery_discharge_power_kw=5.0),
        )
    )

    assert result.status is SimulationStatus.BATTERY_POWER_VIOLATION
    assert result.intervals[0].requested_motor_power_kw == pytest.approx(0.0)
    assert result.intervals[0].battery_power_shortfall_kw == pytest.approx(5.0)


def test_energy_feasible_route_can_be_power_infeasible() -> None:
    result = simulate_drive_cycle(
        inputs(
            acceleration_cycle(),
            vehicle_parameters=vehicle(max_battery_discharge_power_kw=1.0),
            initial_soc=1.0,
        )
    )

    assert result.energy_deficit_kwh == pytest.approx(0.0)
    assert result.final_soc > 0.2
    assert result.status is SimulationStatus.BATTERY_POWER_VIOLATION


def test_power_diagnostics_are_deterministic() -> None:
    parameters = vehicle(max_motor_mechanical_power_kw=10.0, max_battery_discharge_power_kw=12.0)
    first = simulate_drive_cycle(inputs(acceleration_cycle(), vehicle_parameters=parameters))
    second = simulate_drive_cycle(inputs(acceleration_cycle(), vehicle_parameters=parameters))

    assert first == second
