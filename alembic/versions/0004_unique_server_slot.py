"""A rack slot holds at most one server.

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("server_rack_position_key", "server", ["rack", "position"])


def downgrade() -> None:
    op.drop_constraint("server_rack_position_key", "server", type_="unique")
