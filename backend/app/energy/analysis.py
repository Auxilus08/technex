"""Deterministic bounded scenarios and one-factor sensitivity analysis."""

from dataclasses import dataclass, replace
from enum import StrEnum
from math import isfinite

from app.energy.model import simulate_drive_cycle
from app.energy.types import SimulationInputs, SimulationResult


class AnalysisParameter(StrEnum):
    PAYLOAD_MASS_KG = "payload_mass_kg"
    ROLLING_RESISTANCE_COEFFICIENT = "rolling_resistance_coefficient"
    DRAG_COEFFICIENT = "drag_coefficient"
    FRONTAL_AREA_M2 = "frontal_area_m2"
    SPEED_PROFILE_SCALE = "speed_profile_scale"
    GRADE_OFFSET_FRACTION = "grade_offset_fraction"
    AUXILIARY_POWER_KW = "auxiliary_power_kw"
    DRIVETRAIN_EFFICIENCY = "drivetrain_efficiency"


@dataclass(frozen=True, slots=True)
class ScenarioParameterBound:
    """Caller-supplied deterministic bounds; these are not calibrated statistics."""

    parameter: AnalysisParameter
    nominal_value: float
    conservative_value: float | None
    optimistic_value: float | None
    source: str
    justification: str
    assumptions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name, value in (
            ("nominal_value", self.nominal_value),
            ("conservative_value", self.conservative_value),
            ("optimistic_value", self.optimistic_value),
        ):
            if value is not None and not isfinite(value):
                raise ValueError(f"{name} must be finite when provided")
            if value is not None:
                _validate_parameter_value(self.parameter, value)
        if not self.source.strip() or not self.justification.strip():
            raise ValueError("scenario source and justification are required")


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    name: str
    result: SimulationResult
    changed_parameters: tuple[str, ...]
    parameter_bounds: tuple[ScenarioParameterBound, ...]
    assumptions: tuple[str, ...]
    complete: bool = True


@dataclass(frozen=True, slots=True)
class UncertaintyAnalysis:
    """Bounded scenario outputs, explicitly not confidence intervals."""

    nominal: ScenarioResult
    conservative: ScenarioResult | None
    optimistic: ScenarioResult | None
    limitations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SensitivityRequest:
    parameter: AnalysisParameter
    perturbed_value: float
    justification: str
    available: bool = True
    unavailable_reason: str | None = None

    def __post_init__(self) -> None:
        if not isfinite(self.perturbed_value):
            raise ValueError("perturbed_value must be finite")
        if not self.justification.strip():
            raise ValueError("sensitivity justification is required")
        if not self.available and not self.unavailable_reason:
            raise ValueError("unavailable sensitivity requests require a reason")


@dataclass(frozen=True, slots=True)
class SensitivityResult:
    parameter: AnalysisParameter
    baseline: SimulationResult
    perturbed: SimulationResult | None
    baseline_value: float | None
    perturbed_value: float
    justification: str
    unavailable_reason: str | None = None


def _validate_parameter_value(parameter: AnalysisParameter, value: float) -> None:
    if parameter is AnalysisParameter.PAYLOAD_MASS_KG and value < 0:
        raise ValueError("payload_mass_kg must be non-negative")
    if (
        parameter
        in (
            AnalysisParameter.ROLLING_RESISTANCE_COEFFICIENT,
            AnalysisParameter.DRAG_COEFFICIENT,
            AnalysisParameter.FRONTAL_AREA_M2,
            AnalysisParameter.AUXILIARY_POWER_KW,
        )
        and value < 0
    ):
        raise ValueError(f"{parameter.value} must be non-negative")
    if parameter is AnalysisParameter.SPEED_PROFILE_SCALE and value <= 0:
        raise ValueError("speed_profile_scale must be positive")
    if parameter is AnalysisParameter.DRIVETRAIN_EFFICIENCY and not 0 < value <= 1:
        raise ValueError("drivetrain_efficiency must be in (0, 1]")
    if parameter is AnalysisParameter.GRADE_OFFSET_FRACTION and abs(value) > 1.5:
        raise ValueError("grade_offset_fraction is outside the supported grade bound")


def _nominal_parameter_value(inputs: SimulationInputs, parameter: AnalysisParameter) -> float:
    if parameter is AnalysisParameter.PAYLOAD_MASS_KG:
        return inputs.payload_mass_kg
    if parameter is AnalysisParameter.ROLLING_RESISTANCE_COEFFICIENT:
        return inputs.vehicle.rolling_resistance_coefficient
    if parameter is AnalysisParameter.DRAG_COEFFICIENT:
        return inputs.vehicle.drag_coefficient
    if parameter is AnalysisParameter.FRONTAL_AREA_M2:
        return inputs.vehicle.frontal_area_m2
    if parameter is AnalysisParameter.SPEED_PROFILE_SCALE:
        return 1.0
    if parameter is AnalysisParameter.GRADE_OFFSET_FRACTION:
        return 0.0
    if parameter is AnalysisParameter.AUXILIARY_POWER_KW:
        return inputs.vehicle.auxiliary_power_kw
    if parameter is AnalysisParameter.DRIVETRAIN_EFFICIENCY:
        return inputs.vehicle.drivetrain_efficiency
    raise ValueError(f"unsupported analysis parameter: {parameter}")


def _apply_parameter(
    inputs: SimulationInputs, parameter: AnalysisParameter, value: float
) -> SimulationInputs:
    if parameter is AnalysisParameter.PAYLOAD_MASS_KG:
        return replace(inputs, payload_mass_kg=value)
    if parameter is AnalysisParameter.ROLLING_RESISTANCE_COEFFICIENT:
        vehicle = replace(inputs.vehicle, rolling_resistance_coefficient=value)
        return replace(inputs, vehicle=vehicle)
    if parameter is AnalysisParameter.DRAG_COEFFICIENT:
        return replace(inputs, vehicle=replace(inputs.vehicle, drag_coefficient=value))
    if parameter is AnalysisParameter.FRONTAL_AREA_M2:
        return replace(inputs, vehicle=replace(inputs.vehicle, frontal_area_m2=value))
    if parameter is AnalysisParameter.AUXILIARY_POWER_KW:
        return replace(inputs, vehicle=replace(inputs.vehicle, auxiliary_power_kw=value))
    if parameter is AnalysisParameter.DRIVETRAIN_EFFICIENCY:
        return replace(inputs, vehicle=replace(inputs.vehicle, drivetrain_efficiency=value))
    if parameter is AnalysisParameter.SPEED_PROFILE_SCALE:
        _validate_parameter_value(parameter, value)
        cycle = tuple(
            replace(point, speed_m_s=point.speed_m_s * value) for point in inputs.drive_cycle
        )
        return replace(inputs, drive_cycle=cycle)
    if parameter is AnalysisParameter.GRADE_OFFSET_FRACTION:
        _validate_parameter_value(parameter, value)
        cycle = tuple(
            replace(point, grade_fraction=point.grade_fraction + value)
            for point in inputs.drive_cycle
        )
        if any(abs(point.grade_fraction) > 1.5 for point in cycle):
            raise ValueError("grade_offset_fraction creates an unsupported grade")
        return replace(inputs, drive_cycle=cycle)
    raise ValueError(f"unsupported analysis parameter: {parameter}")


def _scenario(
    inputs: SimulationInputs, name: str, values: tuple[tuple[ScenarioParameterBound, float], ...]
) -> ScenarioResult:
    scenario_inputs = inputs
    assumptions: list[str] = []
    changed: list[str] = []
    bounds: list[ScenarioParameterBound] = []
    for bound, value in values:
        scenario_inputs = _apply_parameter(scenario_inputs, bound.parameter, value)
        changed.append(f"{bound.parameter.value}={value}")
        assumptions.extend(bound.assumptions)
        bounds.append(bound)
    return ScenarioResult(
        name=name,
        result=simulate_drive_cycle(scenario_inputs),
        changed_parameters=tuple(changed),
        parameter_bounds=tuple(bounds),
        assumptions=tuple(dict.fromkeys(assumptions)),
        complete=True,
    )


def simulate_bounded_scenarios(
    inputs: SimulationInputs, bounds: tuple[ScenarioParameterBound, ...]
) -> UncertaintyAnalysis:
    """Run nominal plus explicitly bounded scenarios without statistical claims."""

    seen: set[AnalysisParameter] = set()
    for bound in bounds:
        if bound.parameter in seen:
            raise ValueError(f"duplicate scenario parameter: {bound.parameter.value}")
        seen.add(bound.parameter)
        actual_nominal = _nominal_parameter_value(inputs, bound.parameter)
        if abs(actual_nominal - bound.nominal_value) > 1e-12:
            raise ValueError(
                f"nominal value mismatch for {bound.parameter.value}: "
                f"expected {actual_nominal}, got {bound.nominal_value}"
            )

    nominal = _scenario(inputs, "nominal", ())
    conservative_values = tuple(
        (bound, bound.conservative_value)
        for bound in bounds
        if bound.conservative_value is not None
    )
    optimistic_values = tuple(
        (bound, bound.optimistic_value) for bound in bounds if bound.optimistic_value is not None
    )
    limitations: list[str] = []
    if len(conservative_values) != len(bounds):
        limitations.append("one or more parameters have no conservative bound")
    if len(optimistic_values) != len(bounds):
        limitations.append("one or more parameters have no optimistic bound")
    conservative = (
        _scenario(inputs, "conservative", conservative_values)
        if conservative_values and len(conservative_values) == len(bounds)
        else None
    )
    optimistic = (
        _scenario(inputs, "optimistic", optimistic_values)
        if optimistic_values and len(optimistic_values) == len(bounds)
        else None
    )
    return UncertaintyAnalysis(nominal, conservative, optimistic, tuple(limitations))


def analyze_sensitivity(
    inputs: SimulationInputs, requests: tuple[SensitivityRequest, ...]
) -> tuple[SensitivityResult, ...]:
    """Run independent one-factor perturbations from the same nominal input."""

    baseline = simulate_drive_cycle(inputs)
    results: list[SensitivityResult] = []
    for request in requests:
        baseline_value = _nominal_parameter_value(inputs, request.parameter)
        if not request.available:
            results.append(
                SensitivityResult(
                    request.parameter,
                    baseline,
                    None,
                    baseline_value,
                    request.perturbed_value,
                    request.justification,
                    request.unavailable_reason,
                )
            )
            continue
        try:
            perturbed_inputs = _apply_parameter(inputs, request.parameter, request.perturbed_value)
            perturbed = simulate_drive_cycle(perturbed_inputs)
        except ValueError as exc:
            results.append(
                SensitivityResult(
                    request.parameter,
                    baseline,
                    None,
                    baseline_value,
                    request.perturbed_value,
                    request.justification,
                    str(exc),
                )
            )
        else:
            results.append(
                SensitivityResult(
                    request.parameter,
                    baseline,
                    perturbed,
                    baseline_value,
                    request.perturbed_value,
                    request.justification,
                )
            )
    return tuple(results)
