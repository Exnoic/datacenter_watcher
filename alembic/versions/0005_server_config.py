"""BMC credential store, AD group templates and server config jobs.

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "credential",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("username", sa.String, nullable=False),
        sa.Column("password_enc", sa.String, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_credential_name", "credential", ["name"], unique=True)
    op.create_table(
        "ad_template",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("groups", sa.JSON, nullable=False),
    )
    op.create_index("ix_ad_template_name", "ad_template", ["name"], unique=True)
    op.create_table(
        "config_job",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("server_serial", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("request", sa.JSON, nullable=False),
        sa.Column("steps", sa.JSON, nullable=False),
        sa.Column("error", sa.String),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_config_job_server_serial", "config_job", ["server_serial"])
    op.create_index("ix_config_job_status", "config_job", ["status"])
    # at most one active job per server, enforced across processes
    op.create_index(
        "uq_config_job_active_server", "config_job", ["server_serial"], unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_table("config_job")
    op.drop_table("ad_template")
    op.drop_table("credential")
