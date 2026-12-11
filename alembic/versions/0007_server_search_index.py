"""Trigram indexes so the config page can search servers by substring.

Revision ID: 0007
Revises: 0006
"""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

COLUMNS = ("name", "ip", "serial_number")


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return  # pg_trgm is Postgres-only; other databases just scan
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for c in COLUMNS:
        op.execute(f"CREATE INDEX ix_server_{c}_trgm ON server USING gin ({c} gin_trgm_ops)")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for c in COLUMNS:
        op.execute(f"DROP INDEX IF EXISTS ix_server_{c}_trgm")
