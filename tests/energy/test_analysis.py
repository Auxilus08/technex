import pytest
from app.energy import (
    AnalysisParameter,
    BatteryParameters,
    DriveCyclePoint,
    InputProvenance,
    ScenarioParameterBound,
    SensitivityRequest,
    SimulationInputs,
    VehiclePhysicalParameters,
    analyze_sensitivity,
    simulate_bounded_scenarios,
    simulate_drive_cycle,
)


def base_inputs() -> SimulationInputs:
    return SimulationInputs(
        vehicle=VehiclePhysicalParameters(
            curb_mass_kg=1_600.0,
            frontal_area_m2=2.4,
            drag_coefficient=0.29,
            rolling_resistance_coefficient=0.01,
            drivetrain_efficiency=0.92,
            regenerative_efficiency=0.7,
            max_regen_power_kw=50.0,
            max_battery_charge_power_kw=40.0,
            auxiliary_power_kw=1.2,
        ),
        payload_mass_kg=100.0,
        battery=BatteryParameters(20.0, 0.8, 0.2),
        drive_cycle=(
            DriveCyclePoint(0.0, 15.0, 0.02),
            DriveCyclePoint(10.0, 15.0, 0.02),
        ),
        provenance=InputProvenance("fixture", "fixture"),
    )


def test_bounded_scenarios_are_explicit_and_deterministic() -> None:
    bounds = (
        ScenarioParameterBound(
            AnalysisParameter.PAYLOAD_MASS_KG,
            100.0,
            200.0,
            50.0,
            "payload manifest bounds",
            "dispatch manifest may change by a known range",
            ("not a statistical interval",),
        ),
    )

    first = simulate_bounded_scenarios(base_inputs(), bounds)
    second = simulate_bounded_scenarios(base_inputs(), bounds)

    assert first == second
    assert first.conservative is not None
    assert first.optimistic is not None
    assert (
        first.conservative.result.propulsion_energy_kwh > first.nominal.result.propulsion_energy_kwh
    )
    assert (
        first.optimistic.result.propulsion_energy_kwh < first.nominal.result.propulsion_energy_kwh
    )
    assert first.conservative.parameter_bounds == bounds
    assert first.nominal.result == simulate_drive_cycle(base_inputs())


def test_missing_scenario_bound_is_reported_as_limitation() -> None:
    bounds = (
        ScenarioParameterBound(
            AnalysisParameter.DRAG_COEFFICIENT,
            0.29,
            0.35,
            None,
            "vehicle specification",
            "upper drag bound from the vehicle specification",
        ),
    )

    analysis = simulate_bounded_scenarios(base_inputs(), bounds)

    assert analysis.conservative is not None
    assert analysis.optimistic is None
    assert analysis.limitations == ("one or more parameters have no optimistic bound",)


def test_sensitivity_changes_one_parameter_from_same_baseline() -> None:
    results = analyze_sensitivity(
        base_inputs(),
        (
            SensitivityRequest(
                AnalysisParameter.PAYLOAD_MASS_KG,
                300.0,
                "stress the declared payload input",
            ),
            SensitivityRequest(
                AnalysisParameter.DRAG_COEFFICIENT,
                0.40,
                "vehicle specification upper case",
            ),
        ),
    )

    assert len(results) == 2
    assert all(item.perturbed is not None for item in results)
    assert results[0].baseline == results[1].baseline
    assert results[0].baseline_value == 100.0
    assert results[1].baseline_value == 0.29
    assert results[0].perturbed is not None
    assert results[0].perturbed.propulsion_energy_kwh > results[0].baseline.propulsion_energy_kwh
    assert results[1].perturbed is not None
    assert results[1].perturbed.propulsion_energy_kwh > results[1].baseline.propulsion_energy_kwh


def test_scenarios_validate_nominal_and_physical_bounds_without_mutating_inputs() -> None:
    inputs = base_inputs()
    before = inputs
    with pytest.raises(ValueError, match="nominal value mismatch"):
        simulate_bounded_scenarios(
            inputs,
            (
                ScenarioParameterBound(
                    AnalysisParameter.PAYLOAD_MASS_KG, 999.0, 200.0, 50.0, "s", "j"
                ),
            ),
        )
    with pytest.raises(ValueError, match="non-negative"):
        ScenarioParameterBound(AnalysisParameter.DRAG_COEFFICIENT, 0.29, -0.1, 0.2, "s", "j")
    assert inputs == before


def test_all_sensitivity_parameters_are_supported_and_repeated_results_match() -> None:
    inputs = base_inputs()
    requests = (
        SensitivityRequest(AnalysisParameter.PAYLOAD_MASS_KG, 120.0, "payload"),
        SensitivityRequest(AnalysisParameter.ROLLING_RESISTANCE_COEFFICIENT, 0.02, "rolling"),
        SensitivityRequest(AnalysisParameter.DRAG_COEFFICIENT, 0.35, "drag"),
        SensitivityRequest(AnalysisParameter.FRONTAL_AREA_M2, 2.8, "area"),
        SensitivityRequest(AnalysisParameter.SPEED_PROFILE_SCALE, 1.05, "speed"),
        SensitivityRequest(AnalysisParameter.GRADE_OFFSET_FRACTION, 0.01, "grade"),
        SensitivityRequest(AnalysisParameter.AUXILIARY_POWER_KW, 2.0, "auxiliary"),
        SensitivityRequest(AnalysisParameter.DRIVETRAIN_EFFICIENCY, 0.9, "efficiency"),
    )
    first = analyze_sensitivity(inputs, requests)
    second = analyze_sensitivity(inputs, requests)

    assert first == second
    assert all(result.perturbed is not None for result in first)
    assert inputs == base_inputs()


def test_unavailable_sensitivity_is_explicit() -> None:
    result = analyze_sensitivity(
        base_inputs(),
        (
            SensitivityRequest(
                AnalysisParameter.GRADE_OFFSET_FRACTION,
                0.01,
                "not identifiable",
                False,
                "grade unavailable",
            ),
        ),
    )[0]

    assert result.perturbed is None
    assert result.unavailable_reason == "grade unavailable"
