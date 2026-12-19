"""Create EV fleet master-data tables.

Revision ID: 0001_master_data
"""

import sqlalchemy as sa
from alembic import op

revision = "0001_master_data"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "battery_specs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("nominal_capacity_kwh", sa.Numeric(10, 3), nullable=False),
        sa.Column("usable_capacity_kwh", sa.Numeric(10, 3), nullable=False),
        sa.Column("min_reserve_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("default_consumption_kwh_per_km", sa.Numeric(8, 4), nullable=False),
        sa.Column("max_charge_power_kw", sa.Numeric(10, 3)),
        sa.CheckConstraint("nominal_capacity_kwh > 0", name="battery_nominal_positive"),
        sa.CheckConstraint(
            "usable_capacity_kwh > 0 AND usable_capacity_kwh <= nominal_capacity_kwh",
            name="battery_usable_valid",
        ),
        sa.CheckConstraint(
            "min_reserve_pct >= 0 AND min_reserve_pct <= 100", name="battery_reserve_pct_valid"
        ),
        sa.CheckConstraint(
            "default_consumption_kwh_per_km > 0", name="battery_consumption_positive"
        ),
        sa.CheckConstraint(
            "max_charge_power_kw IS NULL OR max_charge_power_kw > 0",
            name="battery_charge_power_positive",
        ),
    )
    op.create_table(
        "vehicles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("fleet_code", sa.String(40), nullable=False, unique=True),
        sa.Column(
            "battery_spec_id",
            sa.String(36),
            sa.ForeignKey("battery_specs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("vehicle_type", sa.String(40), nullable=False),
        sa.Column("payload_capacity_kg", sa.Numeric(10, 2), nullable=False),
        sa.Column("depot_latitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("depot_longitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.CheckConstraint("payload_capacity_kg >= 0", name="vehicle_payload_nonnegative"),
        sa.CheckConstraint(
            "depot_latitude >= -90 AND depot_latitude <= 90", name="vehicle_depot_lat_valid"
        ),
        sa.CheckConstraint(
            "depot_longitude >= -180 AND depot_longitude <= 180", name="vehicle_depot_lon_valid"
        ),
    )
    op.create_index("ix_vehicles_status", "vehicles", ["status"])
    op.create_table(
        "vehicle_availability",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "vehicle_id",
            sa.String(36),
            sa.ForeignKey("vehicles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("availability_status", sa.String(20), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.CheckConstraint("ends_at > starts_at", name="availability_valid_interval"),
    )
    op.create_index(
        "ix_vehicle_availability_window",
        "vehicle_availability",
        ["vehicle_id", "starts_at", "ends_at"],
    )
    op.create_table(
        "vehicle_states",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "vehicle_id",
            sa.String(36),
            sa.ForeignKey("vehicles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("soc_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("odometer_km", sa.Numeric(12, 2)),
        sa.Column("latitude", sa.Numeric(9, 6)),
        sa.Column("longitude", sa.Numeric(9, 6)),
        sa.Column("operational_status", sa.String(20), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.CheckConstraint("soc_pct >= 0 AND soc_pct <= 100", name="vehicle_state_soc_valid"),
        sa.CheckConstraint(
            "odometer_km IS NULL OR odometer_km >= 0", name="vehicle_state_odometer_nonnegative"
        ),
        sa.CheckConstraint(
            "latitude IS NULL OR latitude >= -90 AND latitude <= 90",
            name="vehicle_state_lat_valid",
        ),
        sa.CheckConstraint(
            "longitude IS NULL OR longitude >= -180 AND longitude <= 180",
            name="vehicle_state_lon_valid",
        ),
        sa.UniqueConstraint(
            "vehicle_id", "observed_at", "source", name="uq_vehicle_state_observed_source"
        ),
    )
    op.create_index(
        "ix_vehicle_states_vehicle_observed", "vehicle_states", ["vehicle_id", "observed_at"]
    )
    op.create_table(
        "deliveries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("external_reference", sa.String(80), unique=True),
        sa.Column("destination_latitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("destination_longitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("load_kg", sa.Numeric(10, 2), nullable=False),
        sa.Column("service_duration_minutes", sa.Integer, nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("preferred_deadline_at", sa.DateTime(timezone=True)),
        sa.Column("window_is_hard", sa.Boolean, nullable=False),
        sa.Column("priority", sa.Integer, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.CheckConstraint("load_kg >= 0", name="delivery_load_nonnegative"),
        sa.CheckConstraint("service_duration_minutes >= 0", name="delivery_service_nonnegative"),
        sa.CheckConstraint("window_end > window_start", name="delivery_window_valid"),
        sa.CheckConstraint(
            "destination_latitude >= -90 AND destination_latitude <= 90", name="delivery_lat_valid"
        ),
        sa.CheckConstraint(
            "destination_longitude >= -180 AND destination_longitude <= 180",
            name="delivery_lon_valid",
        ),
        sa.CheckConstraint(
            "(window_is_hard = TRUE AND preferred_deadline_at IS NULL) OR "
            "(window_is_hard = FALSE AND preferred_deadline_at IS NOT NULL "
            "AND preferred_deadline_at >= window_start AND preferred_deadline_at <= window_end)",
            name="delivery_deadline_mode_valid",
        ),
        sa.CheckConstraint("priority >= 1 AND priority <= 5", name="delivery_priority_valid"),
    )
    op.create_index(
        "ix_deliveries_status_window", "deliveries", ["status", "window_start", "window_end"]
    )
    op.create_table(
        "charging_stations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("latitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("longitude", sa.Numeric(9, 6), nullable=False),
        sa.Column("operating_start", sa.Time),
        sa.Column("operating_end", sa.Time),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.CheckConstraint("latitude >= -90 AND latitude <= 90", name="station_lat_valid"),
        sa.CheckConstraint("longitude >= -180 AND longitude <= 180", name="station_lon_valid"),
    )
    op.create_index("ix_charging_stations_location", "charging_stations", ["latitude", "longitude"])
    op.create_table(
        "charging_connectors",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "station_id",
            sa.String(36),
            sa.ForeignKey("charging_stations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("connector_code", sa.String(40), nullable=False),
        sa.Column("connector_type", sa.String(30), nullable=False),
        sa.Column("power_kw", sa.Numeric(10, 3), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.CheckConstraint("power_kw > 0", name="connector_power_positive"),
        sa.UniqueConstraint("station_id", "connector_code", name="uq_connector_station_code"),
    )
    op.create_index(
        "ix_charging_connectors_station_status", "charging_connectors", ["station_id", "status"]
    )


def downgrade() -> None:
    op.drop_index("ix_charging_connectors_station_status", table_name="charging_connectors")
    op.drop_table("charging_connectors")
    op.drop_index("ix_charging_stations_location", table_name="charging_stations")
    op.drop_table("charging_stations")
    op.drop_index("ix_deliveries_status_window", table_name="deliveries")
    op.drop_table("deliveries")
    op.drop_index("ix_vehicle_states_vehicle_observed", table_name="vehicle_states")
    op.drop_table("vehicle_states")
    op.drop_index("ix_vehicle_availability_window", table_name="vehicle_availability")
    op.drop_table("vehicle_availability")
    op.drop_index("ix_vehicles_status", table_name="vehicles")
    op.drop_table("vehicles")
    op.drop_table("battery_specs")
