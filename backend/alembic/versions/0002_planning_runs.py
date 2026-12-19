"""Persist planning requests and computed results.

Revision ID: 0002_planning_runs
Revises: 0001_master_data
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_planning_runs"
down_revision = "0001_master_data"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "planning_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("profile", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_snapshot", sa.JSON(), nullable=False),
        sa.Column("result_snapshot", sa.JSON()),
        sa.Column("error_detail", sa.Text()),
    )


def downgrade() -> None:
    op.drop_table("planning_runs")
