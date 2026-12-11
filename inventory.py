"""Editing of server / sensor display names and rack placement."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from health_check import airflow_key
from models import AlertSettings, Notification, Sensor, Server
from poller import server_health_key
from thresholds import (
    MAX_MARGIN,
    MAX_RISE,
    MAX_THRESHOLD,
    MIN_MARGIN,
    MIN_RISE,
    MIN_THRESHOLD,
    invalidate_cache,
)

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


class ThresholdUpdate(BaseModel):
    """Sets the temperature limit of every listed device; a null threshold restores the default."""
    model_config = ConfigDict(extra="forbid")
    ids: Annotated[list[str], Field(min_length=1, max_length=1000)]
    threshold: Annotated[float, Field(ge=MIN_THRESHOLD, le=MAX_THRESHOLD, allow_inf_nan=False)] | None


def set_temp_threshold(session: Session, table: type[Server] | type[Sensor],
                       update: ThresholdUpdate) -> list[str]:
    """All-or-nothing. Returns the unknown ids (and changes nothing) if any."""
    pk = col(table.serial_number if table is Server else table.sensor_id)  # type: ignore[union-attr]
    ids = set(update.ids)
    devices = session.exec(select(table).where(pk.in_(ids))).all()
    found = {d.serial_number if isinstance(d, Server) else d.sensor_id for d in devices}
    missing = sorted(ids - found)
    if missing:
        return missing
    for device in devices:
        device.temp_threshold = update.threshold
        session.add(device)
    session.commit()
    return []


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_temp_threshold: Annotated[float, Field(ge=MIN_THRESHOLD, le=MAX_THRESHOLD, allow_inf_nan=False)]
    temperature_enabled: bool
    airflow_enabled: bool
    airflow_rise_delta: Annotated[float, Field(ge=MIN_RISE, le=MAX_RISE, allow_inf_nan=False)]
    temp_clear_margin: Annotated[float, Field(ge=MIN_MARGIN, le=MAX_MARGIN, allow_inf_nan=False)]


def save_settings(session: Session, update: SettingsUpdate) -> AlertSettings:
    row = session.get(AlertSettings, 1) or AlertSettings(id=1)
    for field, value in update.model_dump().items():
        setattr(row, field, value)
    session.add(row)
    session.commit()
    session.refresh(row)
    invalidate_cache()
    return row
