from datetime import UTC, datetime

from sqlalchemy import JSON, BigInteger, CheckConstraint, Column, DateTime, Identity, UniqueConstraint
from sqlmodel import Field, SQLModel


class Server(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("rack", "position", name="server_rack_position_key"),)

    serial_number: str = Field(primary_key=True)
    name: str = Field(index=True)
    ip: str = Field(index=True)
    model: str
    health: str
    bios_version: str
    manufacturer: str
    power_state: str
    processor_model: str
    memory: str
    rack: int
    position: int
    zone: int = Field(default = 0)
    # Intake alert limit in °C; None means the global default (AlertSettings).
    temp_threshold: float | None = Field(default=None)


class Sensor(SQLModel, table=True):
    sensor_id: str = Field(primary_key=True)
    ip: str
    location: str
    rack: int
    position: int
    zone: int = Field(default = 0)
    # Air temperature alert limit in °C; None means the global default.
    temp_threshold: float | None = Field(default=None)

class Temperature(SQLModel, table=True):
    __table_args__ = (
        CheckConstraint(
            "(server_serial IS NULL) != (sensor_id IS NULL)", name="temperature_one_source",),
    )

    # Hypertable on "timestamp": Timescale requires the partition column in the PK.
    id: int | None = Field(
        default=None, primary_key=True,
        sa_type=BigInteger, sa_column_args=[Identity()],
    )
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        primary_key=True, sa_type=DateTime(timezone=True),
    )
    value: float | None

    server_serial: str | None = Field(default=None, foreign_key="server.serial_number", index=True)
    sensor_id: str | None = Field(default=None, foreign_key="sensor.sensor_id", index=True)

class Notification(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True)
    message: str
    kind: str = Field(default="other")  # fan, psu, redundancy, airflow, health, unreachable
    severity: str = Field(default="warning")  # critical or warning
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True, sa_type=DateTime(timezone=True))
    resolved_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


def _now() -> datetime:
    return datetime.now(UTC)


class Credential(SQLModel, table=True):
    """A named BMC login. The password is encrypted (see secrets_store), never returned."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    username: str
    password_enc: str
    created_at: datetime = Field(default_factory=_now, sa_type=DateTime(timezone=True))


class AdTemplate(SQLModel, table=True):
    """A reusable set of AD groups, each mapped to a BMC role."""

    __tablename__ = "ad_template"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    groups: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class ConfigJob(SQLModel, table=True):
    """Configuration of one server. Holds no secrets: the job's password lives in memory only."""

    __tablename__ = "config_job"

    id: str = Field(primary_key=True)
    server_serial: str = Field(index=True)
    status: str = Field(index=True)  # queued | running | succeeded | failed
    request: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    steps: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    error: str | None = None
    created_at: datetime = Field(default_factory=_now, sa_type=DateTime(timezone=True))
    started_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    finished_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


class AppUser(SQLModel, table=True):
    """A dashboard login. The password is stored as a salted scrypt hash."""

    __tablename__ = "app_user"

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True)
    password_hash: str
    created_at: datetime = Field(default_factory=_now, sa_type=DateTime(timezone=True))


class AuthSession(SQLModel, table=True):
    """A login session; only the SHA-256 of the cookie token is stored."""

    __tablename__ = "auth_session"

    token_hash: str = Field(primary_key=True)
    user_id: int = Field(foreign_key="app_user.id", ondelete="CASCADE", index=True)
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))


class AlertSettings(SQLModel, table=True):
    """Global alert rules: one row, id 1. A missing row means all defaults."""

    __tablename__ = "alert_settings"

    id: int = Field(default=1, primary_key=True)
    default_temp_threshold: float = Field(default=32.0)
    temperature_enabled: bool = Field(default=True)
    airflow_enabled: bool = Field(default=True)
    airflow_rise_delta: float = Field(default=3.0)
    # An alert resolves only once the reading is this far below its limit (stops flapping).
    temp_clear_margin: float = Field(default=1.0)
