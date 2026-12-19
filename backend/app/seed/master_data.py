"""Create the deterministic Phase 2 synthetic fleet dataset.

The seed intentionally contains operational edge cases but no optimization
outputs: vehicle ``EV-020`` is unavailable, ``EV-019`` starts at low SOC, one
station has an unavailable connector, and connector types vary by station.
"""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy.orm import Session

from app.models import (
    BatterySpec,
    ChargingConnector,
    ChargingStation,
    Delivery,
    Vehicle,
    VehicleAvailability,
    VehicleState,
)

SEED_NAMESPACE = NAMESPACE_URL
DAY_START = datetime(2026, 1, 15, 6, 0, tzinfo=UTC)
DEPOT = (Decimal("21.1458"), Decimal("79.0882"))


def seed_id(kind: str, number: int | str) -> str:
    return str(uuid5(SEED_NAMESPACE, f"ev-fleet-foundation/{kind}/{number}"))


def seed_master_data(session: Session) -> dict[str, int]:
    """Insert the 20/50/5 deterministic master-data fixture.

    The function is idempotent for a fresh database and refuses to duplicate
    the fixture if ``EV-001`` already exists. It returns inserted row counts.
    """
    if session.query(Vehicle).filter_by(fleet_code="EV-001").first() is not None:
        return {
            "battery_specs": 0,
            "vehicles": 0,
            "vehicle_states": 0,
            "availability": 0,
            "deliveries": 0,
            "stations": 0,
            "connectors": 0,
        }

    specs = [
        BatterySpec(
            id=seed_id("battery", 1),
            name="CityVan-50",
            nominal_capacity_kwh=50,
            usable_capacity_kwh=45,
            min_reserve_pct=20,
            default_consumption_kwh_per_km="0.1800",
            max_charge_power_kw=60,
        ),
        BatterySpec(
            id=seed_id("battery", 2),
            name="CargoVan-75",
            nominal_capacity_kwh=75,
            usable_capacity_kwh=67.5,
            min_reserve_pct=20,
            default_consumption_kwh_per_km="0.2100",
            max_charge_power_kw=100,
        ),
        BatterySpec(
            id=seed_id("battery", 3),
            name="BoxTruck-110",
            nominal_capacity_kwh=110,
            usable_capacity_kwh=99,
            min_reserve_pct=20,
            default_consumption_kwh_per_km="0.3200",
            max_charge_power_kw=150,
        ),
        BatterySpec(
            id=seed_id("battery", 4),
            name="LongRangeVan-90",
            nominal_capacity_kwh=90,
            usable_capacity_kwh=81,
            min_reserve_pct=20,
            default_consumption_kwh_per_km="0.1950",
            max_charge_power_kw=120,
        ),
    ]
    session.add_all(specs)

    vehicles: list[Vehicle] = []
    states: list[VehicleState] = []
    availability: list[VehicleAvailability] = []
    for index in range(1, 21):
        spec = specs[(index - 1) % len(specs)]
        vehicle = Vehicle(
            id=seed_id("vehicle", index),
            fleet_code=f"EV-{index:03d}",
            battery_spec_id=spec.id,
            vehicle_type="van" if index <= 16 else "truck",
            payload_capacity_kg=Decimal(500 + (index % 5) * 250),
            depot_latitude=DEPOT[0],
            depot_longitude=DEPOT[1],
            status="maintenance" if index == 20 else "active",
        )
        vehicles.append(vehicle)
        soc = Decimal("18.00") if index == 19 else Decimal(str(52 + ((index * 7) % 44)))
        states.append(
            VehicleState(
                id=seed_id("state", index),
                vehicle_id=vehicle.id,
                observed_at=DAY_START,
                soc_pct=soc,
                odometer_km=Decimal(str(12000 + index * 431)),
                latitude=DEPOT[0],
                longitude=DEPOT[1],
                operational_status="maintenance" if index == 20 else "available",
                source="synthetic",
            )
        )
        availability.append(
            VehicleAvailability(
                id=seed_id("availability", index),
                vehicle_id=vehicle.id,
                starts_at=DAY_START,
                ends_at=DAY_START + timedelta(hours=12),
                availability_status="unavailable" if index == 20 else "available",
                source="synthetic",
            )
        )
    session.add_all([*vehicles, *states, *availability])

    deliveries: list[Delivery] = []
    for index in range(1, 51):
        start = DAY_START + timedelta(minutes=30 + ((index * 17) % 420))
        duration = 30 + ((index * 11) % 45)
        hard = index % 5 != 0
        deliveries.append(
            Delivery(
                id=seed_id("delivery", index),
                external_reference=f"DEL-20260115-{index:03d}",
                destination_latitude=Decimal("21.1458")
                + Decimal(str(((index * 13) % 90 - 45) / 1000)),
                destination_longitude=Decimal("79.0882")
                + Decimal(str(((index * 19) % 100 - 50) / 1000)),
                load_kg=Decimal(str(100 + ((index * 73) % 900))),
                service_duration_minutes=10 + index % 16,
                window_start=start,
                window_end=start + timedelta(minutes=duration),
                preferred_deadline_at=start + timedelta(minutes=duration - 10)
                if not hard
                else None,
                window_is_hard=hard,
                priority=(index % 5) + 1,
                status="pending",
            )
        )
    session.add_all(deliveries)

    station_specs = [
        (1, "Depot Fast Hub", "21.1458", "79.0882", [("CCS", 150), ("CCS", 150), ("Type2", 22)]),
        (2, "North Logistics Hub", "21.1780", "79.0850", [("CCS", 100), ("CHAdeMO", 60)]),
        (
            3,
            "East Logistics Hub",
            "21.1450",
            "79.1300",
            [("CCS", 120), ("Type2", 22), ("Type2", 22)],
        ),
        (4, "South Logistics Hub", "21.1050", "79.0900", [("CHAdeMO", 60), ("CCS", 100)]),
        (5, "West Logistics Hub", "21.1450", "79.0450", [("Type2", 11), ("CCS", 80)]),
    ]
    stations: list[ChargingStation] = []
    connectors: list[ChargingConnector] = []
    for number, name, latitude, longitude, connector_specs in station_specs:
        station = ChargingStation(
            id=seed_id("station", number),
            name=name,
            latitude=latitude,
            longitude=longitude,
            operating_start=time(5, 30),
            operating_end=time(23, 30),
            status="active",
            source="synthetic",
        )
        stations.append(station)
        for connector_number, (connector_type, power) in enumerate(connector_specs, 1):
            connectors.append(
                ChargingConnector(
                    id=seed_id("connector", f"{number}-{connector_number}"),
                    station_id=station.id,
                    connector_code=f"S{number}-C{connector_number}",
                    connector_type=connector_type,
                    power_kw=power,
                    status="unavailable" if number == 5 and connector_number == 1 else "available",
                )
            )
    session.add_all([*stations, *connectors])
    session.commit()
    return {
        "battery_specs": len(specs),
        "vehicles": len(vehicles),
        "vehicle_states": len(states),
        "availability": len(availability),
        "deliveries": len(deliveries),
        "stations": len(stations),
        "connectors": len(connectors),
    }
