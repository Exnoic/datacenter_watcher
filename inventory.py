"""Editing of server / sensor display names and rack placement."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from health_check import airflow_key
from models import Notification, Sensor, Server
from poller import server_health_key

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class PlacementError(Exception):
    """The requested rack/position is already taken."""


# Bounds keep values inside what a Postgres integer holds and what a rack can plausibly have.
Rack = Annotated[int, Field(ge=0, le=9999)]
Slot = Annotated[int, Field(ge=0, le=999)]
Zone = Annotated[int, Field(ge=0, le=999)]


class ServerUpdate(BaseModel):
    """Omitted or null fields are left unchanged."""
    model_config = ConfigDict(extra="forbid")
    name: Label | None = None
    rack: Rack | None = None
    position: Slot | None = None
    zone: Zone | None = None


class SensorUpdate(BaseModel):
    """Omitted or null fields are left unchanged."""
    model_config = ConfigDict(extra="forbid")
    location: Label | None = None
    rack: Rack | None = None
    position: Slot | None = None
    zone: Zone | None = None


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
    old_key = server_health_key(server)
    changes = update.model_dump(exclude_none=True)
    if "rack" in changes or "position" in changes:
        _check_free(session, serial, changes.get("rack", server.rack),
                    changes.get("position", server.position))
    try:
        for field, value in changes.items():
            setattr(server, field, value)
        _rekey(session, old_key, server_health_key(server))  # its query autoflushes the update
        session.add(server)
        session.commit()
    except IntegrityError as exc:  # lost a race for the slot; the unique constraint decides
        session.rollback()
        raise PlacementError("That rack slot is already in use") from exc
    session.refresh(server)
    return server


def update_sensor(session: Session, sensor_id: str, update: SensorUpdate) -> Sensor | None:
    # Unlike servers, sensors have no slot uniqueness: zones may legitimately share a position.
    sensor = session.get(Sensor, sensor_id)
    if sensor is None:
        return None
    old_key = airflow_key(sensor)
    changes = update.model_dump(exclude_none=True)
    for field, value in changes.items():
        setattr(sensor, field, value)
    _rekey(session, old_key, airflow_key(sensor))
    session.add(sensor)
    session.commit()
    session.refresh(sensor)
    return sensor
