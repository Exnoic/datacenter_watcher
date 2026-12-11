"""Alert rules: per-device temperature limit (NULL = default) and the global settings row.

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("server", sa.Column("temp_threshold", sa.Float(), nullable=True))
    op.add_column("sensor", sa.Column("temp_threshold", sa.Float(), nullable=True))
    settings = op.create_table(
        "alert_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("default_temp_threshold", sa.Float(), nullable=False),
        sa.Column("temperature_enabled", sa.Boolean(), nullable=False),
        sa.Column("airflow_enabled", sa.Boolean(), nullable=False),
        sa.Column("airflow_rise_delta", sa.Float(), nullable=False),
        sa.Column("temp_clear_margin", sa.Float(), nullable=False),
        sa.CheckConstraint("id = 1", name="alert_settings_single_row"),
    )
    op.bulk_insert(settings, [{"id": 1, "default_temp_threshold": 32.0, "temperature_enabled": True,
                               "airflow_enabled": True, "airflow_rise_delta": 3.0,
                               "temp_clear_margin": 1.0}])


def downgrade() -> None:
    op.drop_table("alert_settings")
    op.drop_column("sensor", "temp_threshold")
    op.drop_column("server", "temp_threshold")
