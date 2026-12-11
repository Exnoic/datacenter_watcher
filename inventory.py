"""Editing of server / sensor display names and rack placement."""

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated
from sqlmodel import Session, col, select

from models import Notification, Sensor, Server

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class PlacementError(Exception):
    """The requested rack/position is already taken."""


class ServerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Label | None = None
    rack: int | None = Field(default=None, ge=0)
    position: int | None = Field(default=None, ge=0)
    zone: int | None = Field(default=None, ge=0)


class SensorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    location: Label | None = None
    rack: int | None = Field(default=None, ge=0)
    position: int | None = Field(default=None, ge=0)
    zone: int | None = Field(default=None, ge=0)


def _server_health_key(name: str, rack: int) -> str:
    return f"server_health:{name}:rack{rack}"


def _airflow_key(sensor_id: str, rack: int) -> str:
    return f"airflow:sensor{sensor_id}:rack{rack}"


def _rekey(session: Session, old: str, new: str) -> None:
    """Alerts are matched by key; keep active ones attached to the renamed/moved device."""
    if old == new:
        return
    for note in session.exec(
        select(Notification).where(col(Notification.key) == old)
        .where(col(Notification.resolved_at).is_(None))
    ).all():
        note.key = new
        session.add(note)


def _check_free(session: Session, serial: str, rack: int, position: int) -> None:
    taken = session.exec(
        select(Server.serial_number)
        .where(col(Server.rack) == rack).where(col(Server.position) == position)
        .where(col(Server.serial_number) != serial)
    ).first()
    if taken is not None:
        raise PlacementError(f"Rack {rack} slot U{position + 1} is already in use")


def update_server(session: Session, serial: str, update: ServerUpdate) -> Server | None:
    server = session.get(Server, serial)
    if server is None:
        return None
    old_key = _server_health_key(server.name, server.rack)
    changes = update.model_dump(exclude_none=True)
    if "rack" in changes or "position" in changes:
        _check_free(session, serial, changes.get("rack", server.rack),
                    changes.get("position", server.position))
    for field, value in changes.items():
        setattr(server, field, value)
    _rekey(session, old_key, _server_health_key(server.name, server.rack))
    session.add(server)
    session.commit()
    session.refresh(server)
    return server


def update_sensor(session: Session, sensor_id: str, update: SensorUpdate) -> Sensor | None:
    sensor = session.get(Sensor, sensor_id)
    if sensor is None:
        return None
    old_key = _airflow_key(sensor.sensor_id, sensor.rack)
    changes = update.model_dump(exclude_none=True)
    for field, value in changes.items():
        setattr(sensor, field, value)
    _rekey(session, old_key, _airflow_key(sensor.sensor_id, sensor.rack))
    session.add(sensor)
    session.commit()
    session.refresh(sensor)
    return sensor
