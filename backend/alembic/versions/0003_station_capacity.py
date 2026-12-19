"""Add explicit shared station power limits for synthetic planning data.

Revision ID: 0003_station_capacity
Revises: 0002_planning_runs
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_station_capacity"
down_revision = "0002_planning_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "charging_stations",
        sa.Column("shared_power_limit_kw", sa.Numeric(10, 3), nullable=False, server_default="150"),
    )
    op.add_column(
        "charging_stations",
        sa.Column("shared_power_basis", sa.String(20), nullable=False, server_default="GRID_INPUT"),
    )
    limits = {
        "Depot Fast Hub": 160,
        "North Logistics Hub": 120,
        "East Logistics Hub": 130,
        "South Logistics Hub": 120,
        "West Logistics Hub": 80,
    }
    for name, limit in limits.items():
        op.execute(
            sa.text(
                "UPDATE charging_stations SET shared_power_limit_kw = :limit "
                "WHERE name = :name AND source = 'synthetic'"
            ).bindparams(limit=limit, name=name)
        )


def downgrade() -> None:
    op.drop_column("charging_stations", "shared_power_basis")
    op.drop_column("charging_stations", "shared_power_limit_kw")
