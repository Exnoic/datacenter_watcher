from datetime import UTC, datetime
from typing import Optional

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Identity
from sqlmodel import Field, Relationship, SQLModel


class Server(SQLModel, table=True):
    serial_number: str = Field(primary_key=True)
    name: str = Field(index=True)
    ip: str = Field(index=True)
    model: str
    health: str
    temperatures: list["Temperature"] = Relationship(back_populates="server")
    bios_version: str
    manufacturer: str
    power_state: str
    processor_model: str
    memory: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True, sa_type=DateTime(timezone=True))
    rack: int
    position: int
    zone: int = Field(default = 0)


class Sensor(SQLModel, table=True):
    sensor_id: str = Field(primary_key=True)
    ip: str
    location: str
    rack: int
    temperatures: list["Temperature"] = Relationship(back_populates="sensor")
    serial: str
    firmware: str
    position: int
    zone: int = Field(default = 0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True, sa_type=DateTime(timezone=True))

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

    server: Optional["Server"] = Relationship(back_populates="temperatures")
    sensor: Optional["Sensor"] = Relationship(back_populates="temperatures")

class Notification(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True)
    message: str
    kind: str = Field(default="other")  # fan, psu, redundancy, airflow, health, unreachable
    severity: str = Field(default="warning")  # critical or warning
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True, sa_type=DateTime(timezone=True))
    resolved_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
