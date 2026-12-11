from datetime import UTC, datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Identity, UniqueConstraint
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


class Sensor(SQLModel, table=True):
    sensor_id: str = Field(primary_key=True)
    ip: str
    location: str
    rack: int
    position: int
    zone: int = Field(default = 0)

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
