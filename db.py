import os
from pathlib import Path
from typing import Annotated

from fastapi import Depends
from sqlmodel import Session, create_engine, select

from models import Sensor, Server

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
