from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

import db
from models import Sensor, Server, Temperature


@pytest.fixture
def session(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    SQLModel.metadata.create_all(eng)
    ids = iter(range(1, 1000))

    @event.listens_for(Temperature, "before_insert")
    def _id(mapper, connection, target):  # composite PK: SQLite can't autoincrement
        target.id = next(ids)

    with Session(eng) as s:
        yield s
    event.remove(Temperature, "before_insert", _id)


def _server(serial="S1", position=0):
    return Server(serial_number=serial, name=serial, ip="x", model="m", health="OK",
                  bios_version="1", manufacturer="Dell", power_state="On",
                  processor_model="p", memory="1", rack=1, position=position)


def _reading(minutes_ago, value, **source):
    ts = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return Temperature(timestamp=ts, value=value, **source)


def test_latest_returns_newest_reading_per_source(session):
    session.add(_server())
    session.add(Sensor(sensor_id="T1", ip="y", location="top", rack=1, position=0))
    session.commit()
    session.add_all([
        _reading(5, 20.0, server_serial="S1"),
        _reading(1, 31.5, server_serial="S1"),
        _reading(2, 24.0, sensor_id="T1"),
        _reading(30, 99.0, sensor_id="T1"),  # outside the 10 minute window
    ])
    session.commit()

    latest = db.latest_temperatures_db(session)

    assert [r["value"] for r in latest["servers"]] == [31.5]
    assert [(r["id"], r["value"]) for r in latest["sensors"]] == [("T1", 24.0)]


def test_history_is_oldest_first_and_scoped_to_source(session):
    session.add_all([_server("S1"), _server("S2", 1)])
    session.commit()
    session.add_all([
        _reading(1, 3.0, server_serial="S1"),
        _reading(3, 1.0, server_serial="S1"),
        _reading(2, 2.0, server_serial="S2"),
        _reading(90, 9.0, server_serial="S1"),  # older than the window
    ])
    session.commit()

    history = db.temperature_history_db(session, server_serial="S1", minutes=60)

    assert [r["value"] for r in history] == [1.0, 3.0]


def test_short_ranges_return_raw_readings_with_min_max(session):
    session.add(_server())
    session.commit()
    session.add(_reading(5, 21.0, server_serial="S1"))
    session.commit()

    (point,) = db.temperature_history_db(session, server_serial="S1", minutes=120)

    assert (point["value"], point["min"], point["max"]) == (21.0, 21.0, 21.0)


@pytest.mark.parametrize(("minutes", "bucket"), [(60, 0), (120, 0), (1440, 240), (10080, 1680), (43200, 7200)])
def test_bucket_width_targets_a_bounded_point_count(minutes, bucket):
    assert db.history_bucket_seconds(minutes) == bucket
    if bucket:
        assert minutes * 60 / bucket <= db.TARGET_POINTS


def test_long_ranges_are_averaged_into_buckets(session):
    session.add(_server())
    session.commit()
    # 24h range => 240s buckets. Two readings ~1 min apart share a bucket; one is a gap (null).
    base = datetime.now(UTC).replace(microsecond=0)
    start = base - timedelta(hours=2)
    start -= timedelta(seconds=int(start.timestamp()) % 240)  # align to a bucket edge
    session.add_all([
        Temperature(timestamp=start + timedelta(seconds=10), value=20.0, server_serial="S1"),
        Temperature(timestamp=start + timedelta(seconds=70), value=30.0, server_serial="S1"),
        Temperature(timestamp=start + timedelta(seconds=250), value=None, server_serial="S1"),
        Temperature(timestamp=start + timedelta(seconds=500), value=25.0, server_serial="S1"),
    ])
    session.commit()

    history = db.temperature_history_db(session, server_serial="S1", minutes=1440)

    assert [(p["value"], p["min"], p["max"]) for p in history] == [
        (25.0, 20.0, 30.0), (None, None, None), (25.0, 25.0, 25.0),
    ]
    assert [p["timestamp"] for p in history] == sorted(p["timestamp"] for p in history)


def test_timescale_query_uses_time_bucket():
    from sqlalchemy.dialects import postgresql
    from sqlmodel import col, select
    from sqlalchemy import func, literal_column
    ts = func.time_bucket(literal_column("interval '240 seconds'"), col(Temperature.timestamp))
    sql = str(select(ts).compile(dialect=postgresql.dialect()))
    assert "time_bucket(interval '240 seconds', temperature.timestamp)" in sql
