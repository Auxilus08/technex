"""Deterministic longitudinal EV energy simulation."""

from math import atan, cos, sin

from app.energy.types import (
    EstimateReliability,
    InputProvenance,
    IntervalResult,
    PowerViolation,
    RouteQuality,
    SimulationInputs,
    SimulationResult,
    SimulationStatus,
)


def invalid_input_result(
    error: str, *, model_version: str = "longitudinal-energy-v1"
) -> SimulationResult:
    """Return a typed invalid result for boundary adapters that prefer results."""

    return SimulationResult(
        model_version=model_version,
        intervals=(),
        initial_soc=0.0,
        final_soc=0.0,
        minimum_soc=0.0,
        total_distance_km=0.0,
        propulsion_energy_kwh=0.0,
        auxiliary_energy_kwh=0.0,
        regenerative_energy_kwh=0.0,
        friction_braking_energy_kwh=0.0,
        energy_deficit_kwh=0.0,
        net_battery_energy_kwh=0.0,
        feasible=False,
        first_reserve_violation_interval=None,
        provenance=InputProvenance(
            vehicle_parameter_source="invalid input",
            route_profile_source="invalid input",
        ),
        status=SimulationStatus.INVALID_INPUT,
        violation_statuses=(SimulationStatus.INVALID_INPUT,),
        input_error=error,
        route_quality=RouteQuality.INVALID_OR_INCONSISTENT_SAMPLES,
        quality_issues=(error,),
        estimate_reliability=EstimateReliability.UNAVAILABLE,
    )


def simulate_drive_cycle_safe(inputs: object) -> SimulationResult:
    """Return `INVALID_INPUT` instead of raising for an untyped boundary value."""

    if not isinstance(inputs, SimulationInputs):
        return invalid_input_result("inputs must be a SimulationInputs instance")
    return simulate_drive_cycle(inputs)


def simulate_drive_cycle(inputs: SimulationInputs) -> SimulationResult:
    """Simulate a sampled drive cycle using piecewise-constant midpoint physics.

    Each interval uses midpoint speed and grade, constant acceleration derived
    from endpoint speeds, and constant battery-side power. Energy is integrated
    as power multiplied by interval duration. Positive battery delta is energy
    drawn from the battery; negative delta is net battery charging.
    """

    vehicle = inputs.vehicle
    battery = inputs.battery
    total_mass = vehicle.curb_mass_kg + inputs.payload_mass_kg
    stored_energy_kwh = battery.usable_capacity_kwh * battery.initial_soc
    reserve_energy_kwh = battery.usable_capacity_kwh * battery.minimum_reserve_soc
    intervals: list[IntervalResult] = []
    first_violation: int | None = 0 if stored_energy_kwh < reserve_energy_kwh - 1e-12 else None
    total_propulsion = 0.0
    total_auxiliary = 0.0
    total_regenerative = 0.0
    total_friction = 0.0
    total_deficit = 0.0
    total_requested_discharge = 0.0
    total_requested_net = 0.0
    total_actual_supplied = 0.0
    total_unserved = 0.0
    total_unserved_motor = 0.0
    total_unserved_battery = 0.0
    power_violations: list[PowerViolation] = []

    for index, (start, end) in enumerate(
        zip(inputs.drive_cycle, inputs.drive_cycle[1:], strict=False)
    ):
        stored_energy_before_kwh = stored_energy_kwh
        duration_s = end.timestamp_s - start.timestamp_s
        midpoint_speed = (start.speed_m_s + end.speed_m_s) / 2.0
        midpoint_grade = (start.grade_fraction + end.grade_fraction) / 2.0
        midpoint_wind = (start.wind_along_route_m_s + end.wind_along_route_m_s) / 2.0
        acceleration = (end.speed_m_s - start.speed_m_s) / duration_s
        theta = atan(midpoint_grade)
        relative_air_speed = midpoint_speed - midpoint_wind

        rolling_force = (
            total_mass * vehicle.gravity_m_s2 * vehicle.rolling_resistance_coefficient * cos(theta)
        )
        aerodynamic_force = (
            0.5
            * vehicle.air_density_kg_m3
            * vehicle.drag_coefficient
            * vehicle.frontal_area_m2
            * relative_air_speed
            * abs(relative_air_speed)
        )
        grade_force = total_mass * vehicle.gravity_m_s2 * sin(theta)
        acceleration_force = total_mass * acceleration
        total_force = rolling_force + aerodynamic_force + grade_force + acceleration_force
        wheel_power_kw = total_force * midpoint_speed / 1000.0
        auxiliary_energy_kwh = vehicle.auxiliary_power_kw * duration_s / 3600.0
        requested_motor_power_kw = max(0.0, wheel_power_kw)
        available_motor_power_kw = vehicle.max_motor_mechanical_power_kw
        motor_power_shortfall_kw = (
            max(0.0, requested_motor_power_kw - available_motor_power_kw)
            if available_motor_power_kw is not None
            else 0.0
        )
        propulsion_power_kw = requested_motor_power_kw / vehicle.drivetrain_efficiency
        requested_battery_discharge_power_kw = max(
            0.0, propulsion_power_kw + vehicle.auxiliary_power_kw
        )
        available_battery_discharge_power_kw = vehicle.max_battery_discharge_power_kw
        battery_power_shortfall_kw = (
            max(
                0.0,
                requested_battery_discharge_power_kw - available_battery_discharge_power_kw,
            )
            if available_battery_discharge_power_kw is not None
            else 0.0
        )

        if motor_power_shortfall_kw > 1e-12 and available_motor_power_kw is not None:
            power_violations.append(
                PowerViolation(
                    interval_index=index,
                    start_timestamp_s=start.timestamp_s,
                    end_timestamp_s=end.timestamp_s,
                    limit_type="motor_mechanical_output_wheel_side",
                    requested_power_kw=requested_motor_power_kw,
                    available_power_kw=available_motor_power_kw,
                    shortfall_kw=motor_power_shortfall_kw,
                )
            )
        if battery_power_shortfall_kw > 1e-12 and available_battery_discharge_power_kw is not None:
            power_violations.append(
                PowerViolation(
                    interval_index=index,
                    start_timestamp_s=start.timestamp_s,
                    end_timestamp_s=end.timestamp_s,
                    limit_type="battery_discharge",
                    requested_power_kw=requested_battery_discharge_power_kw,
                    available_power_kw=available_battery_discharge_power_kw,
                    shortfall_kw=battery_power_shortfall_kw,
                )
            )

        if wheel_power_kw >= 0.0:
            propulsion_energy = wheel_power_kw / vehicle.drivetrain_efficiency * duration_s / 3600.0
            regenerative_energy = 0.0
            friction_energy = 0.0
        else:
            braking_power_kw = -wheel_power_kw
            captured_wheel_power_kw = min(braking_power_kw, vehicle.max_regen_power_kw)
            battery_regen_power_kw = captured_wheel_power_kw * vehicle.regenerative_efficiency
            battery_regen_power_kw = min(
                battery_regen_power_kw, vehicle.max_battery_charge_power_kw
            )
            headroom_kwh = max(0.0, battery.usable_capacity_kwh - stored_energy_kwh)
            battery_regen_power_kw = min(battery_regen_power_kw, headroom_kwh * 3600.0 / duration_s)
            regenerative_energy = battery_regen_power_kw * duration_s / 3600.0
            propulsion_energy = 0.0
            friction_energy = max(
                0.0,
                braking_power_kw * duration_s / 3600.0
                - regenerative_energy / vehicle.regenerative_efficiency,
            )

        requested_battery_discharge_energy = propulsion_energy + auxiliary_energy_kwh
        available_battery_energy = stored_energy_before_kwh + regenerative_energy
        actual_battery_energy_supplied = min(
            requested_battery_discharge_energy, available_battery_energy
        )
        unserved_battery_energy = max(
            0.0, requested_battery_discharge_energy - actual_battery_energy_supplied
        )
        requested_net_battery_energy_delta = (
            requested_battery_discharge_energy - regenerative_energy
        )
        battery_energy_delta = actual_battery_energy_supplied - regenerative_energy
        stored_energy_kwh = (
            stored_energy_before_kwh - actual_battery_energy_supplied + regenerative_energy
        )
        energy_deficit_kwh = unserved_battery_energy
        stored_energy_kwh = min(battery.usable_capacity_kwh, max(0.0, stored_energy_kwh))
        soc_after = stored_energy_kwh / battery.usable_capacity_kwh
        if stored_energy_kwh < reserve_energy_kwh - 1e-12 and first_violation is None:
            first_violation = index

        intervals.append(
            IntervalResult(
                start_timestamp_s=start.timestamp_s,
                end_timestamp_s=end.timestamp_s,
                duration_s=duration_s,
                distance_m=(
                    end.segment_distance_m
                    if end.segment_distance_m is not None
                    else midpoint_speed * duration_s
                ),
                acceleration_m_s2=acceleration,
                grade_fraction=midpoint_grade,
                relative_air_speed_m_s=relative_air_speed,
                total_mass_kg=total_mass,
                rolling_force_n=rolling_force,
                aerodynamic_force_n=aerodynamic_force,
                grade_force_n=grade_force,
                acceleration_force_n=acceleration_force,
                total_force_n=total_force,
                wheel_power_kw=wheel_power_kw,
                auxiliary_energy_kwh=auxiliary_energy_kwh,
                propulsion_energy_kwh=propulsion_energy,
                regenerative_energy_kwh=regenerative_energy,
                friction_braking_energy_kwh=friction_energy,
                battery_energy_delta_kwh=battery_energy_delta,
                energy_deficit_kwh=energy_deficit_kwh,
                soc_after=soc_after,
                requested_net_battery_energy_delta_kwh=requested_net_battery_energy_delta,
                requested_battery_discharge_energy_kwh=requested_battery_discharge_energy,
                actual_battery_energy_supplied_kwh=actual_battery_energy_supplied,
                unserved_battery_energy_kwh=unserved_battery_energy,
                regenerative_energy_accepted_kwh=regenerative_energy,
                requested_motor_power_kw=requested_motor_power_kw,
                available_motor_power_kw=available_motor_power_kw,
                motor_power_shortfall_kw=motor_power_shortfall_kw,
                requested_battery_discharge_power_kw=requested_battery_discharge_power_kw,
                available_battery_discharge_power_kw=available_battery_discharge_power_kw,
                battery_power_shortfall_kw=battery_power_shortfall_kw,
            )
        )
        total_propulsion += propulsion_energy
        total_auxiliary += auxiliary_energy_kwh
        total_regenerative += regenerative_energy
        total_friction += friction_energy
        total_deficit += energy_deficit_kwh
        total_requested_discharge += requested_battery_discharge_energy
        total_requested_net += requested_net_battery_energy_delta
        total_actual_supplied += actual_battery_energy_supplied
        total_unserved += unserved_battery_energy
        total_unserved_motor += motor_power_shortfall_kw * duration_s / 3600.0
        total_unserved_battery += battery_power_shortfall_kw * duration_s / 3600.0

    violation_statuses: list[SimulationStatus] = []
    if any(
        violation.limit_type == "motor_mechanical_output_wheel_side"
        for violation in power_violations
    ):
        violation_statuses.append(SimulationStatus.MOTOR_POWER_VIOLATION)
    if any(violation.limit_type == "battery_discharge" for violation in power_violations):
        violation_statuses.append(SimulationStatus.BATTERY_POWER_VIOLATION)
    if total_deficit > 0.0:
        violation_statuses.append(SimulationStatus.ENERGY_DEFICIT)
    if first_violation is not None:
        violation_statuses.append(SimulationStatus.ENERGY_RESERVE_VIOLATION)
    status = violation_statuses[0] if violation_statuses else SimulationStatus.ENERGY_FEASIBLE

    return SimulationResult(
        model_version=inputs.config.model_version,
        intervals=tuple(intervals),
        initial_soc=battery.initial_soc,
        final_soc=stored_energy_kwh / battery.usable_capacity_kwh,
        minimum_soc=min([battery.initial_soc, *(interval.soc_after for interval in intervals)]),
        total_distance_km=sum(interval.distance_m for interval in intervals) / 1000.0,
        propulsion_energy_kwh=total_propulsion,
        auxiliary_energy_kwh=total_auxiliary,
        regenerative_energy_kwh=total_regenerative,
        friction_braking_energy_kwh=total_friction,
        energy_deficit_kwh=total_deficit,
        net_battery_energy_kwh=total_actual_supplied - total_regenerative,
        feasible=not violation_statuses,
        first_reserve_violation_interval=first_violation,
        provenance=inputs.provenance,
        status=status,
        violation_statuses=tuple(violation_statuses),
        power_violations=tuple(power_violations),
        unserved_motor_power_kwh_equivalent=total_unserved_motor,
        unserved_battery_power_kwh_equivalent=total_unserved_battery,
        route_quality=inputs.route_quality,
        quality_issues=inputs.quality_issues,
        estimate_reliability=inputs.estimate_reliability,
        requested_battery_discharge_energy_kwh=total_requested_discharge,
        actual_battery_energy_supplied_kwh=total_actual_supplied,
        unserved_battery_energy_kwh=total_unserved,
        final_stored_energy_kwh=stored_energy_kwh,
        actual_net_battery_energy_kwh=total_actual_supplied - total_regenerative,
        requested_net_battery_energy_kwh=total_requested_net,
    )
