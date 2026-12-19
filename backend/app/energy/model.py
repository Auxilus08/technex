"""Deterministic longitudinal EV energy simulation."""

from math import atan, cos, sin

from app.energy.types import IntervalResult, SimulationInputs, SimulationResult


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

    for index, (start, end) in enumerate(
        zip(inputs.drive_cycle, inputs.drive_cycle[1:], strict=False)
    ):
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

        battery_energy_delta = propulsion_energy + auxiliary_energy_kwh - regenerative_energy
        stored_energy_kwh -= battery_energy_delta
        energy_deficit_kwh = max(0.0, -stored_energy_kwh)
        stored_energy_kwh = min(battery.usable_capacity_kwh, max(0.0, stored_energy_kwh))
        soc_after = stored_energy_kwh / battery.usable_capacity_kwh
        if stored_energy_kwh < reserve_energy_kwh - 1e-12 and first_violation is None:
            first_violation = index

        intervals.append(
            IntervalResult(
                start_timestamp_s=start.timestamp_s,
                end_timestamp_s=end.timestamp_s,
                duration_s=duration_s,
                distance_m=midpoint_speed * duration_s,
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
            )
        )
        total_propulsion += propulsion_energy
        total_auxiliary += auxiliary_energy_kwh
        total_regenerative += regenerative_energy
        total_friction += friction_energy
        total_deficit += energy_deficit_kwh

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
        net_battery_energy_kwh=total_propulsion + total_auxiliary - total_regenerative,
        feasible=first_violation is None,
        first_reserve_violation_interval=first_violation,
        provenance=inputs.provenance,
    )
