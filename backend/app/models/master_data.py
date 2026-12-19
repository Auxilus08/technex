"""Master-data entities for the EV fleet planning foundation.

Coordinates are stored as latitude/longitude numerics so the schema works on
plain PostgreSQL and SQLite test databases. A PostGIS deployment can add a
generated geography(Point, 4326) column or a spatial index later without
changing the canonical coordinate fields.
"""

from datetime import datetime, time
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def new_id() -> str:
    return str(uuid4())


class BatterySpec(Base):
    __tablename__ = "battery_specs"
    __table_args__ = (
        CheckConstraint("nominal_capacity_kwh > 0", name="battery_nominal_positive"),
        CheckConstraint(
            "usable_capacity_kwh > 0 AND usable_capacity_kwh <= nominal_capacity_kwh",
            name="battery_usable_valid",
        ),
        CheckConstraint(
            "min_reserve_pct >= 0 AND min_reserve_pct <= 100", name="battery_reserve_pct_valid"
        ),
        CheckConstraint("default_consumption_kwh_per_km > 0", name="battery_consumption_positive"),
        CheckConstraint(
            "max_charge_power_kw IS NULL OR max_charge_power_kw > 0",
            name="battery_charge_power_positive",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    nominal_capacity_kwh: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    usable_capacity_kwh: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    min_reserve_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=20)
    default_consumption_kwh_per_km: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False)
    max_charge_power_kw: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))

    vehicles: Mapped[list["Vehicle"]] = relationship(back_populates="battery_spec")


class Vehicle(Base):
    __tablename__ = "vehicles"
    __table_args__ = (
        CheckConstraint("payload_capacity_kg >= 0", name="vehicle_payload_nonnegative"),
        CheckConstraint(
            "depot_latitude >= -90 AND depot_latitude <= 90", name="vehicle_depot_lat_valid"
        ),
        CheckConstraint(
            "depot_longitude >= -180 AND depot_longitude <= 180", name="vehicle_depot_lon_valid"
        ),
        Index("ix_vehicles_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    fleet_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    battery_spec_id: Mapped[str] = mapped_column(
        ForeignKey("battery_specs.id", ondelete="RESTRICT"), nullable=False
    )
    vehicle_type: Mapped[str] = mapped_column(String(40), nullable=False)
    payload_capacity_kg: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    depot_latitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    depot_longitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")

    battery_spec: Mapped[BatterySpec] = relationship(back_populates="vehicles")
    availability_windows: Mapped[list["VehicleAvailability"]] = relationship(
        back_populates="vehicle", cascade="all, delete-orphan"
    )
    state_samples: Mapped[list["VehicleState"]] = relationship(
        back_populates="vehicle", cascade="all, delete-orphan"
    )


class VehicleAvailability(Base):
    __tablename__ = "vehicle_availability"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="availability_valid_interval"),
        Index("ix_vehicle_availability_window", "vehicle_id", "starts_at", "ends_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    vehicle_id: Mapped[str] = mapped_column(
        ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    availability_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="available"
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")

    vehicle: Mapped[Vehicle] = relationship(back_populates="availability_windows")


class VehicleState(Base):
    __tablename__ = "vehicle_states"
    __table_args__ = (
        CheckConstraint("soc_pct >= 0 AND soc_pct <= 100", name="vehicle_state_soc_valid"),
        CheckConstraint(
            "odometer_km IS NULL OR odometer_km >= 0", name="vehicle_state_odometer_nonnegative"
        ),
        CheckConstraint(
            "latitude IS NULL OR latitude >= -90 AND latitude <= 90",
            name="vehicle_state_lat_valid",
        ),
        CheckConstraint(
            "longitude IS NULL OR longitude >= -180 AND longitude <= 180",
            name="vehicle_state_lon_valid",
        ),
        UniqueConstraint(
            "vehicle_id", "observed_at", "source", name="uq_vehicle_state_observed_source"
        ),
        Index("ix_vehicle_states_vehicle_observed", "vehicle_id", "observed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    vehicle_id: Mapped[str] = mapped_column(
        ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    soc_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    odometer_km: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    operational_status: Mapped[str] = mapped_column(String(20), nullable=False, default="available")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")

    vehicle: Mapped[Vehicle] = relationship(back_populates="state_samples")


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        CheckConstraint("load_kg >= 0", name="delivery_load_nonnegative"),
        CheckConstraint("service_duration_minutes >= 0", name="delivery_service_nonnegative"),
        CheckConstraint("window_end > window_start", name="delivery_window_valid"),
        CheckConstraint(
            "destination_latitude >= -90 AND destination_latitude <= 90", name="delivery_lat_valid"
        ),
        CheckConstraint(
            "destination_longitude >= -180 AND destination_longitude <= 180",
            name="delivery_lon_valid",
        ),
        CheckConstraint(
            "(window_is_hard = TRUE AND preferred_deadline_at IS NULL) OR "
            "(window_is_hard = FALSE AND preferred_deadline_at IS NOT NULL "
            "AND preferred_deadline_at >= window_start AND preferred_deadline_at <= window_end)",
            name="delivery_deadline_mode_valid",
        ),
        CheckConstraint("priority >= 1 AND priority <= 5", name="delivery_priority_valid"),
        Index("ix_deliveries_status_window", "status", "window_start", "window_end"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    external_reference: Mapped[str | None] = mapped_column(String(80), unique=True)
    destination_latitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    destination_longitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    load_kg: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    service_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    preferred_deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_is_hard: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")


class ChargingStation(Base):
    __tablename__ = "charging_stations"
    __table_args__ = (
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="station_lat_valid"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="station_lon_valid"),
        Index("ix_charging_stations_location", "latitude", "longitude"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    latitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    longitude: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    shared_power_limit_kw: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), nullable=False, default=150
    )
    shared_power_basis: Mapped[str] = mapped_column(
        String(20), nullable=False, default="GRID_INPUT"
    )
    operating_start: Mapped[time | None] = mapped_column(Time)
    operating_end: Mapped[time | None] = mapped_column(Time)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="synthetic")

    connectors: Mapped[list["ChargingConnector"]] = relationship(
        back_populates="station", cascade="all, delete-orphan"
    )


class ChargingConnector(Base):
    __tablename__ = "charging_connectors"
    __table_args__ = (
        CheckConstraint("power_kw > 0", name="connector_power_positive"),
        UniqueConstraint("station_id", "connector_code", name="uq_connector_station_code"),
        Index("ix_charging_connectors_station_status", "station_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    station_id: Mapped[str] = mapped_column(
        ForeignKey("charging_stations.id", ondelete="CASCADE"), nullable=False
    )
    connector_code: Mapped[str] = mapped_column(String(40), nullable=False)
    connector_type: Mapped[str] = mapped_column(String(30), nullable=False)
    power_kw: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="available")

    station: Mapped[ChargingStation] = relationship(back_populates="connectors")
