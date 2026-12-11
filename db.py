import os
from pathlib import Path
from typing import Annotated

from fastapi import Depends
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func
from sqlmodel import Session, col, create_engine, select

from models import Sensor, Server, Temperature

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://datacenter:datacenter@localhost:5432/datacenter",
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


def create_db_and_tables():
    """Apply Alembic migrations (schema + Timescale hypertable) up to head."""
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(str(Path(__file__).parent / "alembic.ini")), "head")


def get_session():
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def get_server_db_data(server_id: str, session: Session):
    return session.get(Server, server_id)


def get_servers_db(session: Session, offset: int = 0, limit: int = 100):
    return session.exec(select(Server).offset(offset).limit(limit)).all()

def get_sensors_db(session: Session, offset: int = 0, limit: int = 100):
    return session.exec(select(Sensor).offset(offset).limit(limit)).all()

def zone_creator_db(session, rack):
    servers = session.exec(
        select(Server).where(Server.rack == rack).order_by(Server.position)).all()
    sensors = session.exec(
        select(Sensor).where(Sensor.rack == rack).order_by(Sensor.position)).all()

    if not sensors:
        return

    per_zone = len(servers) // len(sensors)

    for zone, sensor in enumerate(sensors, start=1):
        start = (zone - 1) * per_zone
        is_last = zone == len(sensors)
        end = None if is_last else start + per_zone

        for server in servers[start:end]:
            server.zone = zone
            session.add(server)

        sensor.zone = zone
        session.add(sensor)
    session.commit()

    return "Sucessful"


def latest_temperatures_db(session: Session):
    window = datetime.now(UTC) - timedelta(minutes=10)
    out: dict[str, list[dict]] = {}
    for field, key in ((Temperature.server_serial, "servers"), (Temperature.sensor_id, "sensors")):
        newest = (
            select(col(field).label("source"), func.max(Temperature.timestamp).label("ts"))
            .where(col(field).is_not(None))
            .where(col(Temperature.timestamp) >= window)
            .group_by(col(field))
            .subquery()
        )
        rows = session.exec(
            select(Temperature).join(
                newest,
                and_(col(field) == newest.c.source, col(Temperature.timestamp) == newest.c.ts),
            )
        ).all()
        out[key] = [
            {"id": r.server_serial or r.sensor_id, "value": r.value, "timestamp": r.timestamp}
            for r in rows
        ]
    return out


def temperature_history_db(
    session: Session, *, server_serial: str | None = None,
    sensor_id: str | None = None, minutes: int = 60,
):
    minutes = max(1, min(minutes, 24 * 60))
    since = datetime.now(UTC) - timedelta(minutes=minutes)
    query = select(Temperature).where(col(Temperature.timestamp) >= since)
    if server_serial is not None:
        query = query.where(col(Temperature.server_serial) == server_serial)
    else:
        query = query.where(col(Temperature.sensor_id) == sensor_id)
    rows = session.exec(query.order_by(col(Temperature.timestamp))).all()
    return [{"timestamp": r.timestamp, "value": r.value} for r in rows]
