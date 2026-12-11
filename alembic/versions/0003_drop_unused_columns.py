"""Drop columns nothing reads: server/sensor timestamp, sensor serial/firmware.

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    # Dropping a column also drops its index.
    op.drop_column("server", "timestamp")
    op.drop_column("sensor", "timestamp")
    op.drop_column("sensor", "serial")
    op.drop_column("sensor", "firmware")


def downgrade() -> None:
    op.add_column("sensor", sa.Column("firmware", sa.String, nullable=False, server_default=""))
    op.add_column("sensor", sa.Column("serial", sa.String, nullable=False, server_default=""))
    for table in ("sensor", "server"):
        op.add_column(table, sa.Column("timestamp", TS, nullable=False, server_default=sa.func.now()))
        op.create_index(f"ix_{table}_timestamp", table, ["timestamp"])
