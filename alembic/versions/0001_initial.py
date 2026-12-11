"""Initial schema; temperature becomes a TimescaleDB hypertable.

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")

    op.create_table(
        "server",
        sa.Column("serial_number", sa.String, primary_key=True),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("ip", sa.String, nullable=False),
        sa.Column("model", sa.String, nullable=False),
        sa.Column("health", sa.String, nullable=False),
        sa.Column("bios_version", sa.String, nullable=False),
        sa.Column("manufacturer", sa.String, nullable=False),
        sa.Column("power_state", sa.String, nullable=False),
        sa.Column("processor_model", sa.String, nullable=False),
        sa.Column("memory", sa.String, nullable=False),
        sa.Column("timestamp", TS, nullable=False),
        sa.Column("rack", sa.Integer, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("zone", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_index("ix_server_name", "server", ["name"])
    op.create_index("ix_server_ip", "server", ["ip"])
    op.create_index("ix_server_timestamp", "server", ["timestamp"])

    op.create_table(
        "sensor",
        sa.Column("sensor_id", sa.String, primary_key=True),
        sa.Column("ip", sa.String, nullable=False),
        sa.Column("location", sa.String, nullable=False),
        sa.Column("rack", sa.Integer, nullable=False),
        sa.Column("serial", sa.String, nullable=False),
        sa.Column("firmware", sa.String, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("zone", sa.Integer, nullable=False, server_default="0"),
        sa.Column("timestamp", TS, nullable=False),
    )
    op.create_index("ix_sensor_timestamp", "sensor", ["timestamp"])

    op.create_table(
        "notification",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("key", sa.String, nullable=False),
        sa.Column("message", sa.String, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("resolved_at", TS, nullable=True),
    )
    op.create_index("ix_notification_key", "notification", ["key"])
    op.create_index("ix_notification_created_at", "notification", ["created_at"])

    op.create_table(
        "temperature",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("timestamp", TS, nullable=False),
        sa.Column("value", sa.Float, nullable=True),
        sa.Column("server_serial", sa.String, sa.ForeignKey("server.serial_number"), nullable=True),
        sa.Column("sensor_id", sa.String, sa.ForeignKey("sensor.sensor_id"), nullable=True),
        sa.PrimaryKeyConstraint("id", "timestamp"),
        sa.CheckConstraint(
            "(server_serial IS NULL) != (sensor_id IS NULL)", name="temperature_one_source"
        ),
    )
    op.execute(
        "SELECT create_hypertable('temperature', 'timestamp', chunk_time_interval => INTERVAL '1 day')"
    )
    # create_hypertable already indexes timestamp DESC; add per-source lookups.
    op.create_index("ix_temperature_server_serial_ts", "temperature", ["server_serial", sa.text("timestamp DESC")])
    op.create_index("ix_temperature_sensor_id_ts", "temperature", ["sensor_id", sa.text("timestamp DESC")])
    op.execute("SELECT add_retention_policy('temperature', INTERVAL '90 days')")


def downgrade() -> None:
    for t in ("temperature", "notification", "sensor", "server"):
        op.drop_table(t)
