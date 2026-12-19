from datetime import timedelta

import pytest
from app.db.base import Base
from app.models import BatterySpec, ChargingConnector, ChargingStation, Delivery, Vehicle
from app.seed import seed_master_data
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def test_seed_has_expected_deterministic_counts(session):
    from app.seed.master_data import seed_id

    first = seed_master_data(session)
    assert first["vehicles"] == 20
    assert first["deliveries"] == 50
    assert first["stations"] == 6
    assert first["connectors"] == 15
    assert session.query(Vehicle).count() == 20
    assert session.query(Delivery).count() == 50
    low_soc = session.query(Vehicle).filter_by(fleet_code="EV-019").one()
    unavailable = session.query(Vehicle).filter_by(fleet_code="EV-020").one()
    assert low_soc.state_samples[0].soc_pct == 18
    assert unavailable.status == "maintenance"
    assert unavailable.availability_windows[0].availability_status == "unavailable"
    assert (
        session.query(ChargingConnector)
        .filter_by(connector_code="S5-C1", status="unavailable")
        .count()
        == 1
    )
    station_coordinates = {
        (station.latitude, station.longitude) for station in session.query(ChargingStation).all()
    }
    assert len(station_coordinates) == 6
    latitudes, longitudes = zip(*station_coordinates, strict=True)
    assert max(latitudes) - min(latitudes) >= 0.07
    assert max(longitudes) - min(longitudes) >= 0.08
    outlier = session.query(ChargingStation).filter_by(id=seed_id("station", 6)).one()
    assert outlier.latitude == max(latitudes)
    assert outlier.longitude == max(longitudes)


def test_seed_is_idempotent(session):
    seed_master_data(session)
    second = seed_master_data(session)
    assert all(value == 0 for value in second.values())
    assert session.query(Vehicle).count() == 20


def test_seed_upgrades_existing_five_station_fixture(session):
    from app.seed.master_data import seed_id

    seed_master_data(session)
    station_id = seed_id("station", 6)
    session.query(ChargingConnector).filter_by(station_id=station_id).delete()
    session.query(ChargingStation).filter_by(id=station_id).delete()
    session.commit()

    added = seed_master_data(session)
    assert added["stations"] == 1
    assert added["connectors"] == 3
    assert session.query(ChargingStation).count() == 6
    assert session.query(ChargingConnector).count() == 15
    assert all(value == 0 for value in seed_master_data(session).values())


def test_constraints_reject_invalid_battery(session):
    session.add(
        BatterySpec(
            name="Invalid",
            nominal_capacity_kwh=10,
            usable_capacity_kwh=11,
            min_reserve_pct=20,
            default_consumption_kwh_per_km="0.2",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_delivery_preserves_hard_and_soft_deadline_fields(session):
    seed_master_data(session)
    hard = session.query(Delivery).filter_by(window_is_hard=True).first()
    soft = session.query(Delivery).filter_by(window_is_hard=False).first()
    assert hard is not None and hard.preferred_deadline_at is None
    assert soft is not None and soft.preferred_deadline_at is not None


def test_vehicle_state_unique_source_timestamp(session):
    seed_master_data(session)
    vehicle = session.query(Vehicle).filter_by(fleet_code="EV-001").one()
    state = vehicle.state_samples[0]
    duplicate = type(state)(
        vehicle_id=vehicle.id, observed_at=state.observed_at, soc_pct=50, source="synthetic"
    )
    session.add(duplicate)
    with pytest.raises(IntegrityError):
        session.commit()


def test_vehicle_state_coordinates_are_bounded(session):
    seed_master_data(session)
    vehicle = session.query(Vehicle).filter_by(fleet_code="EV-001").one()
    state = vehicle.state_samples[0]
    state.latitude = 91
    with pytest.raises(IntegrityError):
        session.commit()


def test_deadline_mode_constraint_matches_hard_and_soft_semantics(session):
    seed_master_data(session)
    hard = session.query(Delivery).filter_by(window_is_hard=True).first()
    assert hard is not None
    hard.preferred_deadline_at = hard.window_start
    with pytest.raises(IntegrityError):
        session.commit()

    session.rollback()
    soft = session.query(Delivery).filter_by(window_is_hard=False).first()
    assert soft is not None
    soft.preferred_deadline_at = soft.window_end + timedelta(minutes=1)
    with pytest.raises(IntegrityError):
        session.commit()
