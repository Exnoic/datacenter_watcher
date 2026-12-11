"""Notifications get a kind and a severity.

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notification", sa.Column("kind", sa.String, nullable=False, server_default="other"))
    op.add_column("notification", sa.Column("severity", sa.String, nullable=False, server_default="warning"))
    # Backfill existing rows from their keys.
    op.execute("""
        UPDATE notification SET kind = CASE
            WHEN key LIKE 'server_health:%' THEN 'health'
            WHEN key LIKE 'server_fault:%' THEN split_part(key, ':', 3)
            WHEN key LIKE 'airflow:%' THEN 'airflow'
            ELSE 'other' END
    """)
    op.execute("""
        UPDATE notification SET severity = 'critical'
        WHERE kind IN ('psu', 'redundancy', 'health')
    """)


def downgrade() -> None:
    op.drop_column("notification", "severity")
    op.drop_column("notification", "kind")
