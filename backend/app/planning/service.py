"""Deterministic synthetic fleet assignment using physics checks and CP-SAT."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from itertools import permutations
from math import asin, ceil, cos, radians, sin, sqrt
from typing import Any, Literal

from ortools.sat.python import cp_model
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.charging import (
    CandidateGenerationConfig,
    CandidateGenerationRequest,
    CandidateGenerationStatus,
    CandidateProvenance,
    CapacityPowerInterval,
    ChargingConnectorSpec,
    ChargingCurve,
    ChargingCurvePoint,
    ChargingMode,
    ChargingOpportunity,
    ChargingProvenance,
    ChargingSelectionRequest,
    ChargingSessionRequest,
    ChargingStationSpec,
    ChargingVehicleLimits,
    ConnectorAvailabilitySpec,
    OptimizationProfile,
    PowerBasis,
    ProposedChargingSession,
    SelectionSolverConfig,
    SelectionStatus,
    StationCapacitySpec,
    TimeWindow,
    VehicleAvailabilitySpec,
    generate_charging_candidate_patterns,
    simulate_charging_session,
    solve_charging_selection,
    validate_station_capacity,
)
from app.energy import (
    BatteryParameters,
    DriveCyclePoint,
    InputProvenance,
    SimulationInputs,
    SimulationResult,
    VehiclePhysicalParameters,
    simulate_drive_cycle,
)
from app.models import (
    ChargingConnector,
    ChargingStation,
    Delivery,
    Vehicle,
    VehicleAvailability,
    VehicleState,
)
from app.planning.routing import (
    DeterministicFixtureRoutingProvider,
    Location,
    RouteLeg,
    RouteStop,
    VehicleRoute,
)

SEED_DATE = date(2026, 1, 15)
PROFILE: Literal["DEMO_OPERATIONAL"] = "DEMO_OPERATIONAL"


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    planning_date: date = SEED_DATE
    profile: Literal["DEMO_OPERATIONAL", "AUTHORIZED_ENERGY_OPTIMIZATION"] = PROFILE
    scenario: Literal["BASELINE", "CHARGING_REQUIRED"] = "BASELINE"
    max_time_seconds: float = Field(default=5.0, gt=0, le=30)


class Assignment(BaseModel):
    vehicle_id: str
    fleet_code: str
    delivery_id: str
    reference: str
    route_distance_km: float
    energy_kwh: float
    initial_soc_pct: float
    final_soc_pct: float
    reserve_soc_pct: float
    payload_kg: float
    scheduled_start: str
    scheduled_end: str
    route_model: str


class PlanningResult(BaseModel):
    planning_date: date
    status: Literal["FEASIBLE", "INFEASIBLE"]
    profile: str
    scenario: str
    objectives_included: list[str]
    objectives_excluded: list[str]
    optimizer: dict[str, object]
    assignments: list[Assignment]
    routes: list[VehicleRoute]
    validation: dict[str, object]
    charging_sessions: list[dict[str, object]]
    summary: dict[str, float | int]
    diagnostics: list[str]
    provenance: dict[str, object]


def _number(value: Decimal | float | int) -> float:
    return float(value)


def _output_number(values: dict[str, object], key: str) -> float:
    value = values.get(key)
    if not isinstance(value, (int, float)):
        raise ValueError(f"charging result is missing numeric field {key}")
    return float(value)


def _distance_km(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    # Synthetic straight-line distance with a fixed road-distance factor.
    earth_km = 6371.0088
    d_lat = radians(lat_b - lat_a)
    d_lon = radians(lon_b - lon_a)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat_a)) * cos(radians(lat_b)) * sin(d_lon / 2) ** 2
    return 2 * earth_km * asin(sqrt(a)) * 1.25


def _simulate_delivery(
    vehicle: Vehicle, state: VehicleState, delivery: Delivery, soc: float
) -> tuple[float, SimulationResult]:
    battery = vehicle.battery_spec
    distance_km = (
        _distance_km(
            _number(vehicle.depot_latitude),
            _number(vehicle.depot_longitude),
            _number(delivery.destination_latitude),
            _number(delivery.destination_longitude),
        )
        * 2
    )
    distance_m = distance_km * 1000
    duration = max(distance_m / 10.0, 1.0)
    inputs = SimulationInputs(
        vehicle=VehiclePhysicalParameters(
            curb_mass_kg=3500.0 if vehicle.vehicle_type == "truck" else 2200.0,
            frontal_area_m2=5.2,
            drag_coefficient=0.36,
            rolling_resistance_coefficient=0.012,
            drivetrain_efficiency=0.90,
            regenerative_efficiency=0.65,
            max_regen_power_kw=45.0,
            max_battery_charge_power_kw=60.0,
            auxiliary_power_kw=0.8,
        ),
        payload_mass_kg=_number(delivery.load_kg),
        battery=BatteryParameters(
            usable_capacity_kwh=_number(battery.usable_capacity_kwh),
            initial_soc=soc,
            minimum_reserve_soc=_number(battery.min_reserve_pct) / 100,
        ),
        drive_cycle=(
            DriveCyclePoint(timestamp_s=0.0, speed_m_s=10.0),
            DriveCyclePoint(timestamp_s=duration, speed_m_s=10.0, segment_distance_m=distance_m),
        ),
        provenance=InputProvenance(
            vehicle_parameter_source="synthetic seed vehicle class",
            route_profile_source="synthetic straight-line route estimate",
            fallback_assumptions=(
                "road distance is straight-line distance multiplied by 1.25",
                "flat grade, zero wind, constant 10 m/s, and 0.8 kW auxiliaries",
            ),
        ),
    )
    return distance_km, simulate_drive_cycle(inputs)


def _simulate_route_leg(
    vehicle: Vehicle,
    payload_kg: float,
    initial_soc: float,
    distance_km: float,
    duration_minutes: int,
) -> SimulationResult:
    """Run the existing physics simulator for one synthetic fixture leg."""
    distance_m = distance_km * 1000
    duration_s = max(duration_minutes * 60, 1)
    inputs = SimulationInputs(
        vehicle=VehiclePhysicalParameters(
            curb_mass_kg=3500.0 if vehicle.vehicle_type == "truck" else 2200.0,
            frontal_area_m2=5.2,
            drag_coefficient=0.36,
            rolling_resistance_coefficient=0.012,
            drivetrain_efficiency=0.90,
            regenerative_efficiency=0.65,
            max_regen_power_kw=45.0,
            max_battery_charge_power_kw=60.0,
            auxiliary_power_kw=0.8,
        ),
        payload_mass_kg=payload_kg,
        battery=BatteryParameters(
            usable_capacity_kwh=_number(vehicle.battery_spec.usable_capacity_kwh),
            initial_soc=initial_soc,
            minimum_reserve_soc=_number(vehicle.battery_spec.min_reserve_pct) / 100,
        ),
        drive_cycle=(
            DriveCyclePoint(timestamp_s=0.0, speed_m_s=10.0),
            DriveCyclePoint(
                timestamp_s=float(duration_s),
                speed_m_s=10.0,
                segment_distance_m=distance_m,
            ),
        ),
        provenance=InputProvenance(
            vehicle_parameter_source="synthetic seed vehicle class",
            route_profile_source="synthetic fixture routing provider",
            fallback_assumptions=(
                "fixture geodesic distance multiplied by 1.25; not live road routing",
                "flat grade, zero wind, constant 10 m/s, and 0.8 kW auxiliaries",
            ),
        ),
    )
    return simulate_drive_cycle(inputs)


def _build_and_validate_routes(
    *,
    assignments: list[Assignment],
    vehicles: list[Vehicle],
    deliveries: list[Delivery],
    start_soc: dict[str, float],
    charge_outputs: list[dict[str, object]],
    planning_date: date,
) -> list[VehicleRoute]:
    """Order sorties, re-simulate every leg and independently validate the result."""
    provider = DeterministicFixtureRoutingProvider()
    vehicle_by_id = {item.id: item for item in vehicles}
    delivery_by_id = {item.id: item for item in deliveries}
    charge_by_vehicle = {str(item["vehicle_id"]): item for item in charge_outputs}
    base = datetime.combine(planning_date, time(6, 0), tzinfo=UTC)
    routes: list[VehicleRoute] = []
    for vehicle_id in sorted({item.vehicle_id for item in assignments}):
        vehicle = vehicle_by_id[vehicle_id]
        depot = Location(
            latitude=_number(vehicle.depot_latitude), longitude=_number(vehicle.depot_longitude)
        )
        rows = [item for item in assignments if item.vehicle_id == vehicle_id]
        delivery_rows = {item.delivery_id: delivery_by_id[item.delivery_id] for item in rows}
        charge = charge_by_vehicle.get(vehicle_id)
        charge_end = datetime.fromisoformat(str(charge["end"])) if charge else base
        # Enumerate bounded (<=4) delivery orders and choose the first feasible
        # earliest-window route, with total distance as a deterministic tie break.
        feasible_orders: list[
            tuple[
                datetime, float, tuple[Assignment, ...], list[tuple[datetime, datetime, int, int]]
            ]
        ] = []
        for order in permutations(rows):
            now = max(base, charge_end)
            plan: list[tuple[datetime, datetime, int, int]] = []
            distance_sum = 0.0
            valid = True
            for row in order:
                delivery = delivery_rows[row.delivery_id]
                dest = Location(
                    latitude=_number(delivery.destination_latitude),
                    longitude=_number(delivery.destination_longitude),
                )
                outward_km, outward_min, _ = provider.leg(depot, dest)
                return_km, return_min, _ = provider.leg(dest, depot)
                arrival = now + timedelta(minutes=outward_min)
                window_start = _utc(delivery.window_start)
                window_end = _utc(delivery.window_end)
                service_start = max(arrival, window_start)
                service_end = service_start + timedelta(minutes=delivery.service_duration_minutes)
                route_end = service_end + timedelta(minutes=return_min)
                if service_end > window_end or route_end > base + timedelta(hours=12):
                    valid = False
                    break
                plan.append((service_start, service_end, outward_min, return_min))
                distance_sum += outward_km + return_km
                now = route_end
            if valid:
                feasible_orders.append((now, distance_sum, order, plan))
        if not feasible_orders:
            refs = ", ".join(item.reference for item in rows)
            raise ValueError(
                f"no temporally feasible ordered route for {vehicle.fleet_code}: {refs}"
            )
        _, _, ordered_rows, timing = min(
            feasible_orders,
            key=lambda item: (item[0], item[1], tuple(r.reference for r in item[2])),
        )

        soc = _output_number(charge, "initial_soc_pct") / 100 if charge else start_soc[vehicle_id]
        initial_route_soc = soc
        reserve = _number(vehicle.battery_spec.min_reserve_pct) / 100
        current = depot
        current_time = base
        payload = 0.0
        stops: list[RouteStop] = []
        legs: list[RouteLeg] = []
        if charge:
            charge_start = datetime.fromisoformat(str(charge["start"]))
            charge_end = datetime.fromisoformat(str(charge["end"]))
            stops.append(
                RouteStop(
                    sequence=0,
                    stop_type="DEPOT",
                    location=depot,
                    arrival=base.isoformat(),
                    departure=charge_start.isoformat(),
                    service_minutes=0,
                    payload_before_kg=0,
                    payload_after_kg=0,
                    soc_before_pct=_output_number(charge, "initial_soc_pct"),
                    soc_after_pct=_output_number(charge, "initial_soc_pct"),
                )
            )
            stops.append(
                RouteStop(
                    sequence=1,
                    stop_type="CHARGING",
                    location=depot,
                    arrival=charge_start.isoformat(),
                    departure=charge_end.isoformat(),
                    service_minutes=int(_output_number(charge, "duration_minutes")),
                    payload_before_kg=0,
                    payload_after_kg=0,
                    soc_before_pct=_output_number(charge, "initial_soc_pct"),
                    soc_after_pct=_output_number(charge, "final_soc_pct"),
                    charging_session_id=str(charge["session_id"]),
                )
            )
            stops.append(
                RouteStop(
                    sequence=2,
                    stop_type="DEPOT",
                    location=depot,
                    arrival=charge_end.isoformat(),
                    departure=charge_end.isoformat(),
                    service_minutes=0,
                    payload_before_kg=0,
                    payload_after_kg=0,
                    soc_before_pct=_output_number(charge, "final_soc_pct"),
                    soc_after_pct=_output_number(charge, "final_soc_pct"),
                )
            )
            current_time = charge_end
            soc = _output_number(charge, "final_soc_pct") / 100
        else:
            stops.append(
                RouteStop(
                    sequence=0,
                    stop_type="DEPOT",
                    location=depot,
                    arrival=base.isoformat(),
                    departure=base.isoformat(),
                    service_minutes=0,
                    payload_before_kg=0,
                    payload_after_kg=0,
                    soc_before_pct=soc * 100,
                    soc_after_pct=soc * 100,
                )
            )
        sequence = len(stops)
        total_distance = 0.0
        total_travel = 0
        total_energy = 0.0
        minimum_soc = soc
        for row, (service_start, service_end, outward_min, return_min) in zip(
            ordered_rows, timing, strict=True
        ):
            delivery = delivery_by_id[row.delivery_id]
            destination = Location(
                latitude=_number(delivery.destination_latitude),
                longitude=_number(delivery.destination_longitude),
            )
            current_time = max(current_time, service_start - timedelta(minutes=outward_min))
            depart = current_time
            arrival = depart + timedelta(minutes=outward_min)
            out_km, _, provenance = provider.leg(current, destination)
            before = soc
            sim = _simulate_route_leg(vehicle, _number(delivery.load_kg), soc, out_km, outward_min)
            if not sim.feasible:
                raise ValueError(f"route energy simulation failed before {row.reference}")
            soc = sim.final_soc
            if soc < reserve - 1e-9:
                raise ValueError(
                    f"route reserve violation before {row.reference}; charge or reassign"
                )
            payload = _number(delivery.load_kg)
            stops.append(
                RouteStop(
                    sequence=sequence,
                    stop_type="DEPOT",
                    location=depot,
                    arrival=depart.isoformat(),
                    departure=depart.isoformat(),
                    service_minutes=0,
                    payload_before_kg=0,
                    payload_after_kg=payload,
                    soc_before_pct=before * 100,
                    soc_after_pct=before * 100,
                )
            )
            sequence += 1
            legs.append(
                RouteLeg(
                    origin=current,
                    destination=destination,
                    distance_km=out_km,
                    travel_minutes=outward_min,
                    provenance=provenance,
                    energy_kwh=max(sim.net_battery_energy_kwh, 0),
                    soc_before_pct=before * 100,
                    soc_after_pct=soc * 100,
                )
            )
            total_distance += out_km
            total_travel += outward_min
            total_energy += max(sim.net_battery_energy_kwh, 0)
            minimum_soc = min(minimum_soc, soc)
            if arrival > service_start or service_end > _utc(delivery.window_end):
                raise ValueError(
                    f"independent route time-window validation failed for {row.reference}"
                )
            service_arrival = max(arrival, _utc(delivery.window_start))
            stops.append(
                RouteStop(
                    sequence=sequence,
                    stop_type="DELIVERY",
                    location=destination,
                    arrival=service_arrival.isoformat(),
                    departure=service_end.isoformat(),
                    service_minutes=delivery.service_duration_minutes,
                    payload_before_kg=payload,
                    payload_after_kg=0,
                    soc_before_pct=soc * 100,
                    soc_after_pct=soc * 100,
                    delivery_id=delivery.id,
                )
            )
            sequence += 1
            back_km, _, provenance = provider.leg(destination, depot)
            before_return = soc
            back_sim = _simulate_route_leg(vehicle, 0.0, soc, back_km, return_min)
            if not back_sim.feasible:
                raise ValueError(f"return leg energy simulation failed for {row.reference}")
            soc = back_sim.final_soc
            if soc < reserve - 1e-9:
                raise ValueError(
                    f"return leg reserve violation for {row.reference}; charge or reassign"
                )
            return_arrival = service_end + timedelta(minutes=return_min)
            legs.append(
                RouteLeg(
                    origin=destination,
                    destination=depot,
                    distance_km=back_km,
                    travel_minutes=return_min,
                    provenance=provenance,
                    energy_kwh=max(back_sim.net_battery_energy_kwh, 0),
                    soc_before_pct=before_return * 100,
                    soc_after_pct=soc * 100,
                )
            )
            total_distance += back_km
            total_travel += return_min
            total_energy += max(back_sim.net_battery_energy_kwh, 0)
            minimum_soc = min(minimum_soc, soc)
            stops.append(
                RouteStop(
                    sequence=sequence,
                    stop_type="RETURN_TO_DEPOT",
                    location=depot,
                    arrival=return_arrival.isoformat(),
                    departure=return_arrival.isoformat(),
                    service_minutes=0,
                    payload_before_kg=0,
                    payload_after_kg=0,
                    soc_before_pct=soc * 100,
                    soc_after_pct=soc * 100,
                )
            )
            sequence += 1
            row.scheduled_start = service_start.isoformat()
            row.scheduled_end = service_end.isoformat()
            row.route_distance_km = round(out_km + back_km, 3)
            row.energy_kwh = round(
                max(sim.net_battery_energy_kwh, 0) + max(back_sim.net_battery_energy_kwh, 0), 4
            )
            row.initial_soc_pct = round(before * 100, 2)
            row.final_soc_pct = round(soc * 100, 2)
            row.route_model = sim.model_version
            current = depot
            current_time = return_arrival

        routes.append(
            VehicleRoute(
                route_id=f"route-{vehicle.fleet_code}-{planning_date.isoformat()}",
                vehicle_id=vehicle.id,
                fleet_code=vehicle.fleet_code,
                stops=tuple(stops),
                legs=tuple(legs),
                distance_km=round(total_distance, 3),
                travel_minutes=total_travel,
                modeled_battery_energy_kwh=round(total_energy, 4),
                initial_soc_pct=round(initial_route_soc * 100, 2),
                final_soc_pct=round(soc * 100, 2),
                minimum_soc_pct=round(minimum_soc * 100, 2),
                reserve_soc_pct=round(reserve * 100, 2),
                provenance=provider.name,
            )
        )
    expected = {item.delivery_id for item in assignments}
    actual = [
        stop.delivery_id for route in routes for stop in route.stops if stop.stop_type == "DELIVERY"
    ]
    if set(actual) != expected or len(actual) != len(expected):
        raise ValueError("independent route validation found missing or duplicate delivery stops")
    if any(route.minimum_soc_pct < route.reserve_soc_pct - 1e-7 for route in routes):
        raise ValueError("independent route validation found a reserve violation")
    return routes


def _independently_validate_routes(
    routes: list[VehicleRoute],
    assignments: list[Assignment],
    vehicles: list[Vehicle],
    deliveries: list[Delivery],
    charge_outputs: list[dict[str, object]],
) -> None:
    """Reconstruct route invariants and replay energy after route construction."""
    vehicle_by_id = {item.id: item for item in vehicles}
    delivery_by_id = {item.id: item for item in deliveries}
    assignment_by_delivery = {item.delivery_id: item for item in assignments}
    charging_ids = {str(item["session_id"]) for item in charge_outputs}
    seen: list[str] = []
    for route in routes:
        vehicle = vehicle_by_id[route.vehicle_id]
        if not route.stops or route.stops[0].stop_type != "DEPOT":
            raise ValueError(
                f"independent validation: {route.fleet_code} route does not start at depot"
            )
        if len(route.legs) != sum(stop.stop_type == "DELIVERY" for stop in route.stops) * 2:
            raise ValueError(
                f"independent validation: route leg/stop cardinality mismatch for {route.fleet_code}"
            )
        previous_arrival: datetime | None = None
        for stop in route.stops:
            arrival = datetime.fromisoformat(stop.arrival)
            departure = datetime.fromisoformat(stop.departure)
            if departure < arrival or (previous_arrival is not None and arrival < previous_arrival):
                raise ValueError(
                    f"independent validation: route stop chronology failed for {route.fleet_code}"
                )
            previous_arrival = departure
            if stop.stop_type == "DELIVERY":
                assert stop.delivery_id is not None
                delivery = delivery_by_id[stop.delivery_id]
                assignment = assignment_by_delivery.get(stop.delivery_id)
                if assignment is None or assignment.vehicle_id != route.vehicle_id:
                    raise ValueError(
                        f"independent validation: assignment mismatch at {delivery.external_reference}"
                    )
                if arrival < _utc(delivery.window_start) or departure > _utc(delivery.window_end):
                    raise ValueError(
                        f"independent validation: time window failed at {delivery.external_reference}"
                    )
                if (
                    stop.payload_before_kg > _number(vehicle.payload_capacity_kg)
                    or stop.payload_after_kg != 0
                ):
                    raise ValueError(
                        f"independent validation: payload failed at {delivery.external_reference}"
                    )
                seen.append(stop.delivery_id)
        for stop in route.stops:
            if stop.stop_type == "CHARGING" and stop.charging_session_id not in charging_ids:
                raise ValueError(
                    f"independent validation: charging stop has no selected session for {route.fleet_code}"
                )
        deliveries_on_route = [
            delivery_by_id[stop.delivery_id]
            for stop in route.stops
            if stop.stop_type == "DELIVERY" and stop.delivery_id is not None
        ]
        for index, delivery in enumerate(deliveries_on_route):
            outward = route.legs[index * 2]
            returning = route.legs[index * 2 + 1]
            expected_soc = outward.soc_before_pct / 100
            outbound_sim = _simulate_route_leg(
                vehicle,
                _number(delivery.load_kg),
                expected_soc,
                outward.distance_km,
                outward.travel_minutes,
            )
            return_sim = _simulate_route_leg(
                vehicle,
                0.0,
                returning.soc_before_pct / 100,
                returning.distance_km,
                returning.travel_minutes,
            )
            for leg, replay in ((outward, outbound_sim), (returning, return_sim)):
                if (
                    not replay.feasible
                    or abs(replay.final_soc * 100 - leg.soc_after_pct) > 0.02
                    or abs(max(replay.net_battery_energy_kwh, 0) - leg.energy_kwh) > 0.01
                    or leg.soc_after_pct < route.reserve_soc_pct - 1e-6
                ):
                    raise ValueError(
                        f"independent energy replay failed for {route.fleet_code}/{delivery.external_reference}"
                    )
    expected = {item.delivery_id for item in assignments}
    if len(seen) != len(expected) or set(seen) != expected:
        raise ValueError(
            "independent validation: mandatory delivery coverage is incomplete or duplicated"
        )


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _plan_required_charge(
    *,
    session: Session,
    vehicle: Vehicle,
    initial_soc: float,
    planning_date: date,
) -> tuple[dict[str, object], float, dict[str, object]]:
    """Generate, select, simulate, and independently validate a pre-shift charge."""
    station = session.scalar(
        select(ChargingStation)
        .options(joinedload(ChargingStation.connectors))
        .where(ChargingStation.name == "Depot Fast Hub")
    )
    if station is None or station.status != "active":
        raise ValueError("required-charge scenario has no active Depot Fast Hub")
    connector = next(
        (
            item
            for item in sorted(station.connectors, key=lambda row: row.connector_code)
            if item.status == "available" and item.connector_type == "CCS"
        ),
        None,
    )
    if connector is None:
        raise ValueError(
            "required-charge scenario needs an available CCS connector at Depot Fast Hub"
        )

    horizon = TimeWindow(
        datetime.combine(planning_date, time(6, 0), tzinfo=UTC),
        datetime.combine(planning_date, time(18, 0), tzinfo=UTC),
    )
    operating_start = station.operating_start or time(0, 0)
    operating_end = station.operating_end or time(23, 59)
    station_window = TimeWindow(
        datetime.combine(planning_date, operating_start, tzinfo=UTC),
        datetime.combine(planning_date, operating_end, tzinfo=UTC),
    )
    station_windows = (station_window,)
    basis = PowerBasis(station.shared_power_basis)
    mode = ChargingMode.DC
    connector_power = _number(connector.power_kw)
    efficiency = 0.94  # Explicit synthetic simulator assumption; not G evidence.
    connector_contract = ChargingConnectorSpec(
        station_id=station.id,
        connector_id=connector.id,
        connector_type=connector.connector_type,
        mode=mode,
        rated_power_kw=connector_power,
        power_basis=basis,
        efficiency=efficiency,
        status=connector.status,
        availability_windows=station_windows,
    )
    connector_availability = ConnectorAvailabilitySpec(
        connector_id=connector.id,
        station_id=station.id,
        connector_type=connector.connector_type,
        mode=mode,
        status=connector.status,
        available_windows=station_windows,
        rated_power_kw=connector_power,
        power_basis=basis,
    )
    availability_rows = list(
        session.scalars(
            select(VehicleAvailability).where(
                VehicleAvailability.vehicle_id == vehicle.id,
                VehicleAvailability.availability_status == "available",
            )
        )
    )
    vehicle_windows = tuple(
        TimeWindow(_utc(row.starts_at), _utc(row.ends_at)) for row in availability_rows
    )
    if not any(
        window.start <= horizon.start and horizon.end <= window.end for window in vehicle_windows
    ):
        raise ValueError(
            f"{vehicle.fleet_code} is not available across the charge-planning horizon"
        )
    availability = VehicleAvailabilitySpec(vehicle.id, vehicle_windows)
    charging_limit_kw = _number(vehicle.battery_spec.max_charge_power_kw or connector.power_kw)
    curve = ChargingCurve(
        mode=mode,
        points=(
            ChargingCurvePoint(0.0, charging_limit_kw),
            ChargingCurvePoint(0.8, charging_limit_kw),
            ChargingCurvePoint(1.0, charging_limit_kw * 0.6),
        ),
        source="synthetic demo charge curve assumption",
        model_version="demo-dc-curve-v1",
    )
    vehicle_limits = ChargingVehicleLimits(
        vehicle_id=vehicle.id,
        usable_capacity_kwh=_number(vehicle.battery_spec.usable_capacity_kwh),
        initial_soc=initial_soc,
        maximum_battery_charge_power_kw=charging_limit_kw,
        compatible_connector_types=frozenset({connector.connector_type}),
        supported_modes=frozenset({mode}),
        max_dc_input_power_kw=connector_power,
        charging_curve=curve,
    )
    station_contract = ChargingStationSpec(
        station_id=station.id,
        status=station.status,
        shared_power_limit_kw=_number(station.shared_power_limit_kw),
        shared_power_basis=basis,
        operating_windows=station_windows,
        connectors=(connector_contract,),
    )
    obligation_id = f"pre-shift-charge-{vehicle.fleet_code}"
    opportunity = ChargingOpportunity(
        opportunity_id=obligation_id,
        window=TimeWindow(horizon.start, datetime.combine(planning_date, time(7, 0), tzinfo=UTC)),
        target_soc=0.40,
        minimum_soc_after_session=0.40,
        mandatory=True,
        allow_partial=False,
    )
    provenance = CandidateProvenance(
        charging=ChargingProvenance(
            vehicle_source="deterministic synthetic seed; charge-required scenario SOC override",
            station_source="synthetic station capacity fixture",
            connector_source="synthetic CCS connector capability fixture",
            efficiency_source="synthetic 0.94 simulator assumption; not conversion evidence",
            snapshot_id=f"{planning_date.isoformat()}:{station.id}:{connector.id}:{vehicle.id}",
            assumptions=(
                "scenario EV-001 initial SOC is 21 percent",
                "synthetic vehicle is CCS DC compatible",
                "connector efficiency 0.94 is a simulator assumption and does not support G",
            ),
        ),
        availability_snapshot_id=f"availability:{planning_date.isoformat()}:{vehicle.id}:{connector.id}",
        source="CHARGING_REQUIRED synthetic scenario",
    )
    station_capacity = StationCapacitySpec(
        station_id=station.id,
        status=station.status,
        operating_windows=station_windows,
        maximum_power_kw=_number(station.shared_power_limit_kw),
        power_basis=basis,
    )
    generated = generate_charging_candidate_patterns(
        CandidateGenerationRequest(
            vehicle=vehicle_limits,
            station=station_contract,
            connectors=(connector_availability,),
            vehicle_availability=availability,
            station_capacity=station_capacity,
            planning_horizon=horizon,
            opportunities=(opportunity,),
            provenance=provenance,
            config=CandidateGenerationConfig(
                max_start_slots=4,
                max_candidates_per_opportunity=16,
                max_sessions_per_pattern=1,
                max_patterns_per_vehicle=32,
                include_empty_pattern=True,
            ),
        )
    )
    if (
        generated.status
        not in {
            CandidateGenerationStatus.GENERATED,
            CandidateGenerationStatus.LIMIT_REACHED,
        }
        or not generated.patterns
    ):
        details = "; ".join(item.detail for item in generated.diagnostics[:5])
        raise ValueError(f"charging candidate generation failed: {generated.status}: {details}")

    selected = solve_charging_selection(
        ChargingSelectionRequest(
            patterns=generated.patterns,
            planning_horizon=horizon,
            station_capacities=(station_capacity,),
            mandatory_obligation_ids=(obligation_id,),
            obligation_owners=((obligation_id, vehicle.id),),
            fixed_connectors=(connector_availability,),
            required_vehicle_ids=(vehicle.id,),
            profile=OptimizationProfile.DEMO_OPERATIONAL,
            solver=SelectionSolverConfig(max_time_seconds=2.0),
        )
    )
    if selected.status not in {SelectionStatus.OPTIMAL, SelectionStatus.FEASIBLE}:
        details = "; ".join(item.detail for item in selected.diagnostics)
        raise ValueError(f"charging candidate selection failed: {selected.status}: {details}")
    charge_session = next(
        (
            item
            for pattern in selected.selected_patterns
            for item in pattern.sessions
            if item.start < item.end and item.result.status.value == "COMPLETE"
        ),
        None,
    )
    if charge_session is None:
        raise ValueError("charging selector returned no complete positive-duration session")

    profile = tuple(
        CapacityPowerInterval(piece.start, piece.end, piece.capacity_power_kw())
        for piece in charge_session.power_trace
    )
    proposed = ProposedChargingSession(
        session_id=charge_session.candidate_session_id,
        vehicle_id=charge_session.vehicle_id,
        station_id=charge_session.station_id,
        connector_id=charge_session.connector_id,
        connector_type=charge_session.connector_type,
        mode=charge_session.mode,
        start=charge_session.start,
        end=charge_session.end,
        power_basis=charge_session.power_basis,
        constant_power_kw=profile[0].power_kw if len(profile) == 1 else None,
        power_profile=() if len(profile) == 1 else profile,
    )
    capacity_validation = validate_station_capacity(
        station_capacity,
        (connector_availability,),
        (availability,),
        (proposed,),
    )
    if not capacity_validation.feasible:
        details = "; ".join(item.detail for item in capacity_validation.diagnostics)
        raise ValueError(f"independent charging capacity validation failed: {details}")

    result = charge_session.result
    independently_simulated = simulate_charging_session(
        ChargingSessionRequest(
            vehicle=vehicle_limits,
            station=station_contract,
            connector_id=connector.id,
            requested_start=charge_session.start,
            latest_end=charge_session.end,
            target_soc=opportunity.target_soc,
            minimum_soc_after_session=opportunity.minimum_soc_after_session,
            session_id=charge_session.candidate_session_id,
            provenance=provenance.charging,
        )
    )
    if (
        independently_simulated.status.value != "COMPLETE"
        or independently_simulated.start != charge_session.start
        or independently_simulated.end != charge_session.end
        or abs(independently_simulated.final_soc - result.final_soc) > 1e-10
        or abs(independently_simulated.battery_stored_energy_kwh - result.battery_stored_energy_kwh)
        > 1e-10
        or abs(
            independently_simulated.station_delivered_energy_kwh
            - result.station_delivered_energy_kwh
        )
        > 1e-10
        or abs(independently_simulated.charging_loss_kwh - result.charging_loss_kwh) > 1e-10
    ):
        raise ValueError("selected charge failed independent simulator revalidation")
    if (
        result.final_soc < opportunity.target_soc - 1e-9
        or result.battery_stored_energy_kwh <= 0
        or result.charging_loss_kwh < 0
        or charge_session.end <= charge_session.start
    ):
        raise ValueError("selected charging session failed independent SOC or energy validation")
    session_result: dict[str, object] = {
        "session_id": charge_session.candidate_session_id,
        "vehicle_id": vehicle.id,
        "fleet_code": vehicle.fleet_code,
        "station_id": station.id,
        "station_name": station.name,
        "connector_id": connector.id,
        "connector_code": connector.connector_code,
        "connector_type": connector.connector_type,
        "mode": mode.value,
        "start": charge_session.start.isoformat(),
        "end": charge_session.end.isoformat(),
        "duration_minutes": round(result.duration_s / 60, 2),
        "initial_soc_pct": round(result.initial_soc * 100, 2),
        "final_soc_pct": round(result.final_soc * 100, 2),
        "battery_stored_energy_kwh": round(result.battery_stored_energy_kwh, 4),
        "station_delivered_energy_kwh": round(result.station_delivered_energy_kwh, 4),
        "charging_loss_kwh": round(result.charging_loss_kwh, 4),
        "power_basis": basis.value,
        "station_shared_power_limit_kw": float(station.shared_power_limit_kw),
        "capacity_validated": capacity_validation.feasible,
        "capacity_validator_version": capacity_validation.model_version,
        "charging_session_re_simulated": True,
        "charging_model_version": result.model_version,
        "selection_status": selected.status.value,
        "selected_positive_sessions": sum(
            pattern.session_count for pattern in selected.selected_patterns
        ),
        "efficiency_assumption": "0.94 synthetic simulator assumption; not G evidence",
    }
    stage: dict[str, object] = {
        "status": selected.status.value,
        "objective_name": selected.objective_name,
        "objective_value": selected.objective_value,
        "best_bound": selected.best_bound,
        "optimality_proven": selected.status is SelectionStatus.OPTIMAL,
        "candidate_patterns": len(generated.patterns),
        "excluded_objectives": list(selected.excluded_objectives),
    }
    return session_result, result.final_soc, stage


def create_demo_plan(session: Session, request: PlanRequest) -> PlanningResult:
    if request.profile == "AUTHORIZED_ENERGY_OPTIMIZATION":
        raise ValueError(
            "AUTHORIZED_ENERGY_OPTIMIZATION is unavailable: no trusted approval registry or eligible G/W evidence is configured"
        )
    if request.planning_date != SEED_DATE:
        raise ValueError(f"synthetic fixture supports planning date {SEED_DATE.isoformat()} only")

    vehicles = list(
        session.scalars(
            select(Vehicle)
            .options(
                joinedload(Vehicle.battery_spec),
                joinedload(Vehicle.state_samples),
                joinedload(Vehicle.availability_windows),
            )
            .where(Vehicle.status == "active")
            .order_by(Vehicle.fleet_code)
        ).unique()
    )
    deliveries = list(
        session.scalars(select(Delivery).where(Delivery.status == "pending").order_by(Delivery.id))
    )
    active_stations = list(
        session.scalars(select(ChargingStation).where(ChargingStation.status == "active"))
    )
    active_connectors = list(
        session.scalars(select(ChargingConnector).where(ChargingConnector.status == "available"))
    )
    if len(vehicles) != 19 or len(deliveries) != 50:
        raise ValueError(
            f"planning scope incomplete: expected 19 active vehicles and 50 pending deliveries; found {len(vehicles)} and {len(deliveries)}"
        )
    if len(active_stations) != 6 or (
        request.scenario == "BASELINE" and len(active_connectors) != 14
    ):
        # One of the 15 seeded connectors is deliberately unavailable.
        raise ValueError("station/connector snapshot does not match the seeded scope")

    states: dict[str, VehicleState] = {}
    initial_soc: dict[str, float] = {}
    below_reserve: list[str] = []
    for vehicle in vehicles:
        state = max(vehicle.state_samples, key=lambda item: item.observed_at, default=None)
        if state is None or state.operational_status != "available":
            continue
        starting_soc = _number(state.soc_pct) / 100
        if request.scenario == "CHARGING_REQUIRED" and vehicle.fleet_code == "EV-001":
            starting_soc = 0.21
        initial_soc[vehicle.id] = starting_soc
        if starting_soc < _number(vehicle.battery_spec.min_reserve_pct) / 100:
            below_reserve.append(vehicle.fleet_code)
            continue
        states[vehicle.id] = state
    vehicles = [vehicle for vehicle in vehicles if vehicle.id in states]
    if not vehicles:
        raise ValueError("no vehicles start above their configured battery reserve")

    charge_outputs: list[dict[str, object]] = []
    charge_stage: dict[str, object] | None = None
    forced_delivery_owners: dict[str, str] = {}
    if request.scenario == "CHARGING_REQUIRED":
        charging_vehicle = next((item for item in vehicles if item.fleet_code == "EV-001"), None)
        if charging_vehicle is None:
            raise ValueError("CHARGING_REQUIRED scenario needs active vehicle EV-001")
        delivery_refs = {item.external_reference for item in deliveries}
        forced_refs = ("DEL-20260115-003", "DEL-20260115-014")
        if not set(forced_refs).issubset(delivery_refs):
            raise ValueError("CHARGING_REQUIRED fixture is missing its mandatory demo deliveries")
        session_result, charged_soc, charge_stage = _plan_required_charge(
            session=session,
            vehicle=charging_vehicle,
            initial_soc=initial_soc[charging_vehicle.id],
            planning_date=request.planning_date,
        )
        if charged_soc <= initial_soc[charging_vehicle.id]:
            raise ValueError("charging-required scenario transferred no battery energy")
        initial_soc[charging_vehicle.id] = charged_soc
        charge_outputs.append(session_result)
        forced_delivery_owners = {ref: charging_vehicle.id for ref in forced_refs}

    model: Any = cp_model.CpModel()
    variables: dict[tuple[int, int], Any] = {}
    energy_wh: dict[tuple[int, int], int] = {}
    route_data: dict[tuple[int, int], tuple[float, float]] = {}
    intervals_by_vehicle: dict[int, list[Any]] = {index: [] for index in range(len(vehicles))}
    scheduled_start_vars: dict[tuple[int, int], Any] = {}
    scheduled_durations: dict[tuple[int, int], int] = {}
    charge_end_by_vehicle = {
        str(item["vehicle_id"]): datetime.fromisoformat(str(item["end"])) for item in charge_outputs
    }
    for di, delivery in enumerate(deliveries):
        eligible: list[Any] = []
        for vi, vehicle in enumerate(vehicles):
            if _number(delivery.load_kg) > _number(vehicle.payload_capacity_kg):
                continue
            state = states[vehicle.id]
            distance, full_soc = _simulate_delivery(vehicle, state, delivery, 1.0)
            reserve = _number(vehicle.battery_spec.min_reserve_pct) / 100
            demand = max(0.0, full_soc.net_battery_energy_kwh)
            capacity_kwh = _number(vehicle.battery_spec.usable_capacity_kwh)
            if not full_soc.feasible or demand >= capacity_kwh * (1 - reserve):
                continue
            key = (di, vi)
            var = model.NewBoolVar(f"assign_{di}_{vi}")
            service_minutes = delivery.service_duration_minutes
            task_minutes = max(1, service_minutes)
            window_start = delivery.window_start
            window_end = delivery.window_end
            if window_start.tzinfo is None:
                window_start = window_start.replace(tzinfo=UTC)
            if window_end.tzinfo is None:
                window_end = window_end.replace(tzinfo=UTC)
            base = datetime.combine(request.planning_date, time(6, 0), tzinfo=UTC)
            earliest = max(0, ceil((window_start - base).total_seconds() / 60))
            charge_end = charge_end_by_vehicle.get(vehicle.id)
            if charge_end is not None:
                earliest = max(earliest, ceil((charge_end - base).total_seconds() / 60))
            latest = int((window_end - base).total_seconds() // 60) - task_minutes
            if latest < earliest:
                continue
            start_var = model.NewIntVar(earliest, latest, f"start_{di}_{vi}")
            end_var = model.NewIntVar(
                earliest + task_minutes, latest + task_minutes, f"end_{di}_{vi}"
            )
            interval = model.NewOptionalIntervalVar(
                start_var, task_minutes, end_var, var, f"trip_{di}_{vi}"
            )
            intervals_by_vehicle[vi].append(interval)
            scheduled_start_vars[key] = start_var
            scheduled_durations[key] = task_minutes
            variables[key] = var
            energy_wh[key] = int(round(demand * 1000))
            route_data[key] = (distance, demand)
            eligible.append(var)
        if not eligible:
            raise ValueError(
                f"delivery {delivery.external_reference or delivery.id} has no feasible vehicle"
            )
        model.AddExactlyOne(eligible)

        forced_owner = forced_delivery_owners.get(delivery.external_reference or "")
        if forced_owner is not None:
            forced_key = (di, next(i for i, item in enumerate(vehicles) if item.id == forced_owner))
            if forced_key not in variables:
                raise ValueError(
                    f"mandatory delivery {delivery.external_reference} is not feasible for its required vehicle"
                )
            model.Add(variables[forced_key] == 1)
            for (candidate_di, candidate_vi), variable in variables.items():
                if candidate_di == di and (candidate_di, candidate_vi) != forced_key:
                    model.Add(variable == 0)

    for vi, vehicle in enumerate(vehicles):
        assigned = [variables[(di, vi)] for di in range(len(deliveries)) if (di, vi) in variables]
        if not assigned:
            continue
        model.Add(sum(assigned) <= 4)
        if intervals_by_vehicle[vi]:
            model.AddNoOverlap(intervals_by_vehicle[vi])
        # Service intervals alone allow impossible depot-to-delivery-to-depot
        # turnarounds. Add route travel setup times between successive sorties.
        route_provider = DeterministicFixtureRoutingProvider()
        depot = Location(
            latitude=_number(vehicle.depot_latitude), longitude=_number(vehicle.depot_longitude)
        )
        eligible_deliveries = [di for di in range(len(deliveries)) if (di, vi) in variables]
        for left_pos, left_di in enumerate(eligible_deliveries):
            left_delivery = deliveries[left_di]
            left_location = Location(
                latitude=_number(left_delivery.destination_latitude),
                longitude=_number(left_delivery.destination_longitude),
            )
            _, return_minutes, _ = route_provider.leg(left_location, depot)
            for right_di in eligible_deliveries[left_pos + 1 :]:
                right_delivery = deliveries[right_di]
                right_location = Location(
                    latitude=_number(right_delivery.destination_latitude),
                    longitude=_number(right_delivery.destination_longitude),
                )
                _, outbound_minutes, _ = route_provider.leg(depot, right_location)
                turnaround = return_minutes + outbound_minutes
                left = (left_di, vi)
                right = (right_di, vi)
                before = model.NewBoolVar(f"sortie_{left_di}_{right_di}_{vi}_before")
                after = model.NewBoolVar(f"sortie_{left_di}_{right_di}_{vi}_after")
                both = [variables[left], variables[right]]
                model.Add(before + after == 1).OnlyEnforceIf(both)
                model.Add(
                    scheduled_start_vars[left] + scheduled_durations[left] + turnaround
                    <= scheduled_start_vars[right]
                ).OnlyEnforceIf([*both, before])
                model.Add(
                    scheduled_start_vars[right] + scheduled_durations[right] + turnaround
                    <= scheduled_start_vars[left]
                ).OnlyEnforceIf([*both, after])
        state = states[vehicle.id]
        usable = _number(vehicle.battery_spec.usable_capacity_kwh)
        reserve = _number(vehicle.battery_spec.min_reserve_pct) / 100
        available_wh = int(max(0.0, (initial_soc[vehicle.id] - reserve) * usable * 1000))
        model.Add(
            sum(energy_wh[key] * variables[key] for key in variables if key[1] == vi)
            <= available_wh
        )

    # Scale the rank term below one Wh of total route energy so CP-SAT solves
    # energy first, then a stable vehicle-rank tie-break. Bounds stay exact.
    rank_bound = sum(max(0, len(vehicles) - 1) for _ in deliveries)
    energy_weight = rank_bound + 1
    objective_coefficients = {
        key: demand * energy_weight + key[1] for key, demand in energy_wh.items()
    }
    coefficient_sum_bound = sum(
        max(objective_coefficients[key] for key in variables if key[0] == di)
        for di in range(len(deliveries))
    )
    if coefficient_sum_bound > 2**53 - 1 or coefficient_sum_bound > 2**62 - 1:
        raise ValueError("objective coefficient sum exceeds safe exact solver bounds")
    model.Minimize(sum(objective_coefficients[key] * var for key, var in variables.items()))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = request.max_time_seconds
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.log_search_progress = False
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"CP-SAT could not produce a plan (status={solver.StatusName(status)})")

    assignments: list[Assignment] = []
    vehicle_soc = {vehicle.id: initial_soc[vehicle.id] for vehicle in vehicles}
    selected: list[tuple[int, int, int]] = []
    for di, delivery in enumerate(deliveries):
        choices = [
            vi
            for vi in range(len(vehicles))
            if (di, vi) in variables and solver.Value(variables[(di, vi)])
        ]
        if len(choices) != 1:
            raise RuntimeError(f"selected assignment cardinality is invalid for {delivery.id}")
        vi = choices[0]
        selected.append((solver.Value(scheduled_start_vars[(di, vi)]), di, vi))

    base = datetime.combine(request.planning_date, time(6, 0), tzinfo=UTC)
    for start_minute, di, vi in sorted(selected):
        delivery = deliveries[di]
        vehicle = vehicles[vi]
        before = vehicle_soc[vehicle.id]
        distance, _ = route_data[(di, vi)]
        _, simulation = _simulate_delivery(vehicle, states[vehicle.id], delivery, before)
        reserve = _number(vehicle.battery_spec.min_reserve_pct) / 100
        if not simulation.feasible or simulation.final_soc < reserve - 1e-9:
            raise RuntimeError(
                f"independent energy validation failed for {delivery.external_reference}"
            )
        vehicle_soc[vehicle.id] = simulation.final_soc
        scheduled_start = base + timedelta(minutes=start_minute)
        scheduled_end = scheduled_start + timedelta(minutes=scheduled_durations[(di, vi)])
        assignments.append(
            Assignment(
                vehicle_id=vehicle.id,
                fleet_code=vehicle.fleet_code,
                delivery_id=delivery.id,
                reference=delivery.external_reference or delivery.id,
                route_distance_km=round(distance, 3),
                energy_kwh=round(simulation.net_battery_energy_kwh, 4),
                initial_soc_pct=round(before * 100, 2),
                final_soc_pct=round(simulation.final_soc * 100, 2),
                reserve_soc_pct=round(reserve * 100, 2),
                payload_kg=_number(delivery.load_kg),
                scheduled_start=scheduled_start.isoformat(),
                scheduled_end=scheduled_end.isoformat(),
                route_model=simulation.model_version,
            )
        )

    routes = _build_and_validate_routes(
        assignments=assignments,
        vehicles=vehicles,
        deliveries=deliveries,
        start_soc=initial_soc,
        charge_outputs=charge_outputs,
        planning_date=request.planning_date,
    )
    _independently_validate_routes(routes, assignments, vehicles, deliveries, charge_outputs)
    total_energy = round(sum(item.modeled_battery_energy_kwh for item in routes), 3)
    used_vehicles = len({item.vehicle_id for item in assignments})
    result_status: Literal["FEASIBLE", "INFEASIBLE"] = "FEASIBLE"
    solver_status = solver.StatusName(status)
    return PlanningResult(
        planning_date=request.planning_date,
        status=result_status,
        profile=PROFILE,
        scenario=request.scenario,
        objectives_included=[
            "hard delivery coverage, payload, appointment, availability, and battery-reserve feasibility",
            "CP-SAT minimizes the sum of physics-simulated synthetic depot-round-trip battery-energy proxies in integer Wh at 100 percent start SOC per vehicle/delivery candidate, then applies a bounded stable vehicle-rank term",
            *(
                [
                    "separate charging CP-SAT stage minimizes positive-duration sessions among candidates for the required pre-shift charge"
                ]
                if charge_stage is not None
                else []
            ),
        ],
        objectives_excluded=[
            "G:grid energy (no eligible evidence/approval; route energy is not substituted)",
            "W:charging-start delay (no operational approval)",
            "global joint trade-off between route energy and charge-session count (stages are sequential)",
        ],
        optimizer={
            "name": "OR-Tools CP-SAT sequential stages",
            "version": cp_model.__version__ if hasattr(cp_model, "__version__") else "installed",
            "status": solver_status,
            "optimality_proven": status == cp_model.OPTIMAL,
            "objective_name": "modeled_synthetic_depot_round_trip_battery_energy_wh_at_full_soc_then_stable_vehicle_rank",
            "objective_value": solver.ObjectiveValue(),
            "best_bound": solver.BestObjectiveBound(),
            "wall_time_seconds": solver.WallTime(),
            "workers": 1,
            "stages": {
                "charging_candidate_selection": charge_stage
                or {
                    "status": "NOT_REQUIRED",
                    "objective_name": "none",
                    "optimality_proven": True,
                    "selected_positive_sessions": 0,
                },
                "fleet_assignment": {
                    "status": solver_status,
                    "objective_name": "modeled_synthetic_depot_round_trip_battery_energy_wh_at_full_soc_then_stable_vehicle_rank",
                    "optimality_proven": status == cp_model.OPTIMAL,
                },
            },
        },
        assignments=assignments,
        routes=routes,
        validation={
            "status": "PASSED",
            "independent": True,
            "validator": "ordered-route-replay-v1",
            "checks": [
                "delivery stop coverage and uniqueness",
                "ordered depot-delivery-return route continuity",
                "delivery time windows and service duration",
                "per-sortie payload load and delivery unloading",
                "physics simulator SOC propagation on every route leg",
                "battery reserve after every leg",
                "charging stop and charging simulator result correspondence",
            ],
            "findings": [],
        },
        charging_sessions=charge_outputs,
        summary={
            "deliveries_assigned": len(assignments),
            "vehicles_used": used_vehicles,
            "active_vehicles": len(vehicles),
            "held_out_below_reserve": len(below_reserve),
            "charging_stations": len(active_stations),
            "available_connectors": len(active_connectors),
            "total_route_energy_kwh": total_energy,
            "charging_sessions": len(charge_outputs),
            "charging_battery_stored_energy_kwh": round(
                sum(_output_number(item, "battery_stored_energy_kwh") for item in charge_outputs), 4
            ),
            "charging_loss_kwh": round(
                sum(_output_number(item, "charging_loss_kwh") for item in charge_outputs), 4
            ),
            "charging_station_delivered_energy_kwh": round(
                sum(
                    _output_number(item, "station_delivered_energy_kwh") for item in charge_outputs
                ),
                4,
            ),
            "lowest_final_soc_pct": round(min(route.final_soc_pct for route in routes), 2),
        },
        diagnostics=[
            "Synthetic one-day fixture: direct route distance uses a 1.25 road factor, flat grade, zero wind, and constant 10 m/s.",
            "Selected delivery routes were independently re-simulated in scheduled order; all preserve the configured SOC reserve.",
            "A deterministic route-order stage checks depot-to-delivery and return legs, travel time, delivery windows, and non-overlap; fixture distances are not live road ETAs.",
            *(
                [
                    "Selected charging candidates were generated by the charging simulator, selected by CP-SAT, checked against vehicle/connector windows and station aggregate power, and independently revalidated."
                ]
                if charge_outputs
                else [
                    "The selected routes require no charging under the baseline synthetic model, so no connector reservation was created."
                ]
            ),
            *(
                [
                    f"CHARGING_REQUIRED forced {', '.join(sorted(forced_delivery_owners))} onto EV-001; the scenario begins at 21% SOC and requires the selected pre-shift charge."
                ]
                if forced_delivery_owners
                else []
            ),
            *(
                [
                    "Charging infrastructure was loaded, but no charging sessions were needed; station-capacity contention was therefore not exercised."
                ]
                if not charge_outputs
                else []
            ),
            *(
                [
                    f"Held out below reserve before dispatch: {', '.join(sorted(below_reserve))}; charge before use."
                ]
                if below_reserve
                else []
            ),
            f"Optimization status is {solver_status}; optimality_proven is reported separately.",
        ],
        provenance={
            "dataset": "deterministic synthetic seed",
            "scenario": request.scenario,
            "energy_model": "longitudinal-energy-v1",
            "route_provider": DeterministicFixtureRoutingProvider.name,
            "route_assumption": "synthetic geodesic distance x 1.25; flat grade; zero wind; 10 m/s; not live road routing",
            "evidence_attestation": "not performed; G disabled",
            "human_approval": "not approved; generated plan is a proposal",
        },
    )
