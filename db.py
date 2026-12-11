import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import Depends
from sqlalchemy import and_, func, literal_column
from sqlmodel import Session, col, create_engine, select

from models import Sensor, Server, Temperature

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://datacenter:datacenter@localhost:5432/datacenter",
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


def create_db_and_tables():
    """Apply Alembic migrations (schema + Timescale hypertable) up to head."""
    from alembic.config import Config

    from alembic import command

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


MAX_HISTORY_MINUTES = 30 * 24 * 60  # the hypertable keeps 90 days; the UI offers up to 30
RAW_HISTORY_MINUTES = 120  # ranges up to this are returned as stored readings
TARGET_POINTS = 360
# Bucket widths (seconds) that divide a day, so buckets line up with hours and midnights and
# TimescaleDB's default origin (2000-01-03 00:00 UTC, a whole number of days from the Unix
# epoch) gives the same bucket starts as the epoch-based Python fallback.
BUCKET_WIDTHS = (60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400)


def history_bucket_seconds(minutes: int) -> int:
    """Bucket width for a range: 0 (raw readings) for short ranges, else the narrowest day-dividing
    width that keeps the range within TARGET_POINTS buckets."""
    if minutes <= RAW_HISTORY_MINUTES:
        return 0
    return next(w for w in BUCKET_WIDTHS if minutes * 60 / w <= TARGET_POINTS)


def _history_source(server_serial: str | None, sensor_id: str | None):
    return (
        col(Temperature.server_serial) == server_serial
        if server_serial is not None
        else col(Temperature.sensor_id) == sensor_id
    )


def timescale_history_query(bucket: int, since: datetime, source):
    """Bucketed average/min/max per ``time_bucket`` of ``bucket`` seconds, oldest first."""
    ts = func.time_bucket(literal_column(f"interval '{int(bucket)} seconds'"),
                          col(Temperature.timestamp)).label("ts")
    return (
        select(ts, func.avg(Temperature.value), func.min(Temperature.value),
               func.max(Temperature.value))
        .where(col(Temperature.timestamp) >= since, source)
        .group_by(ts).order_by(ts)
    )


def temperature_history_db(
    session: Session, *, server_serial: str | None = None,
    sensor_id: str | None = None, minutes: int = 60,
):
    """Oldest-first points ``{timestamp, value, min, max}``; ``minutes`` is validated by the API.

    Long ranges are downsampled to at most TARGET_POINTS buckets (value = average): with
    TimescaleDB's ``time_bucket`` inside the database, elsewhere (tests on SQLite) in Python.
    The window starts at the beginning of the bucket containing ``now - minutes`` so the first
    bucket is complete.
    """
    since = datetime.now(UTC) - timedelta(minutes=minutes)
    source = _history_source(server_serial, sensor_id)
    bucket = history_bucket_seconds(minutes)
    if bucket == 0:
        rows = session.exec(
            select(Temperature).where(col(Temperature.timestamp) >= since, source)
            .order_by(col(Temperature.timestamp))
        ).all()
        return [{"timestamp": r.timestamp, "value": r.value, "min": r.value, "max": r.value}
                for r in rows]
    since = datetime.fromtimestamp(int(since.timestamp()) // bucket * bucket, UTC)
    if session.get_bind().dialect.name == "postgresql":
        return history_timescale(session, bucket, since, source)
    return history_python(session, bucket, since, source)


def history_timescale(session: Session, bucket: int, since: datetime, source):
    rows = session.exec(timescale_history_query(bucket, since, source)).all()
    return [{"timestamp": t, "value": _f(avg), "min": _f(lo), "max": _f(hi)}
            for t, avg, lo, hi in rows]


def history_python(session: Session, bucket: int, since: datetime, source):
    raw = session.exec(
        select(Temperature).where(col(Temperature.timestamp) >= since, source)
        .order_by(col(Temperature.timestamp))
    ).all()
    buckets: dict[int, list[float | None]] = {}
    for r in raw:
        start = int(r.timestamp.replace(tzinfo=r.timestamp.tzinfo or UTC).timestamp()) // bucket * bucket
        buckets.setdefault(start, []).append(r.value)
    out = []
    for start, values in sorted(buckets.items()):
        nums = [v for v in values if v is not None]
        out.append({
            "timestamp": datetime.fromtimestamp(start, UTC),
            "value": sum(nums) / len(nums) if nums else None,
            "min": min(nums) if nums else None,
            "max": max(nums) if nums else None,
        })
    return out


def _f(value) -> float | None:
    return None if value is None else float(value)
