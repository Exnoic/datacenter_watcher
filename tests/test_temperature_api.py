import os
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


@pytest.mark.parametrize(("minutes", "bucket"), [(60, 0), (120, 0), (121, 60), (1440, 300), (10080, 1800), (43200, 7200)])
def test_bucket_width_targets_a_bounded_point_count(minutes, bucket):
    assert db.history_bucket_seconds(minutes) == bucket


def test_every_range_gets_a_day_dividing_bucket_within_the_point_budget():
    # Day-dividing widths make Timescale's origin (2000-01-03) and the Python epoch origin agree.
    for minutes in range(db.RAW_HISTORY_MINUTES + 1, db.MAX_HISTORY_MINUTES + 1):
        bucket = db.history_bucket_seconds(minutes)
        assert 86400 % bucket == 0
        assert minutes * 60 / bucket <= db.TARGET_POINTS


def test_long_ranges_are_averaged_into_buckets(session):
    session.add(_server())
    session.commit()
    # 24h range => 300s buckets. Two readings in one bucket, a null-only bucket, a lone reading.
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)
    start -= timedelta(seconds=int(start.timestamp()) % 300)  # align to a bucket edge
    session.add_all([
        Temperature(timestamp=start + timedelta(seconds=10), value=20.0, server_serial="S1"),
        Temperature(timestamp=start + timedelta(seconds=70), value=30.0, server_serial="S1"),
        Temperature(timestamp=start + timedelta(seconds=310), value=None, server_serial="S1"),
        Temperature(timestamp=start + timedelta(seconds=650), value=25.0, server_serial="S1"),
    ])
    session.commit()

    history = db.temperature_history_db(session, server_serial="S1", minutes=1440)

    assert [(p["value"], p["min"], p["max"]) for p in history] == [
        (25.0, 20.0, 30.0), (None, None, None), (25.0, 25.0, 25.0),
    ]
    assert [p["timestamp"] for p in history] == sorted(p["timestamp"] for p in history)
    assert all(int(p["timestamp"].timestamp()) % 300 == 0 for p in history)


def test_first_bucket_is_complete(session):
    session.add(_server())
    session.commit()
    # 24h range: a reading 24h + 1 min ago is outside the range but inside the first bucket
    # (the window starts at that bucket's beginning), so the bucket's average is not partial.
    since = datetime.now(UTC) - timedelta(hours=24)
    first_edge = since.replace(microsecond=0) - timedelta(seconds=int(since.timestamp()) % 300)
    session.add_all([
        Temperature(timestamp=first_edge + timedelta(seconds=1), value=10.0, server_serial="S1"),
        Temperature(timestamp=first_edge + timedelta(seconds=299), value=20.0, server_serial="S1"),
    ])
    session.commit()

    (first, *_) = db.temperature_history_db(session, server_serial="S1", minutes=1440)

    assert first["timestamp"] == first_edge
    assert first["value"] == 15.0


def test_timescale_statement_is_the_one_production_runs():
    from sqlalchemy.dialects import postgresql
    from sqlmodel import col

    stmt = db.timescale_history_query(1800, datetime(2026, 1, 1, tzinfo=UTC), col(Temperature.sensor_id) == "T1")
    sql = str(stmt.compile(dialect=postgresql.dialect()))
    assert "time_bucket(interval '1800 seconds', temperature.timestamp)" in sql
    assert "avg(temperature.value)" in sql and "GROUP BY" in sql and "ORDER BY" in sql


TIMESCALE_URL = os.environ.get("TIMESCALE_TEST_URL")


def _require_throwaway_db(url: str) -> None:
    """The parity test drops the app tables, so it must never run against a real database."""
    from sqlalchemy.engine import make_url

    assert (make_url(url).database or "").endswith("_test"), \
        "TIMESCALE_TEST_URL must point at a throwaway database whose name ends in _test"


@pytest.mark.parametrize("url", ["postgresql+psycopg://u:p@h/datacenter", "postgresql+psycopg://u:p@h/"])
def test_parity_test_refuses_a_non_test_database(url):
    with pytest.raises(AssertionError, match="_test"):
        _require_throwaway_db(url)


def test_parity_test_accepts_a_test_database():
    _require_throwaway_db("postgresql+psycopg://u:p@h/datacenter_test")


@pytest.mark.skipif(not TIMESCALE_URL, reason="needs a TimescaleDB: set TIMESCALE_TEST_URL")
def test_timescale_and_python_buckets_agree_for_every_range():
    """Runs against real TimescaleDB in CI: both paths must return identical points."""
    from sqlmodel import col

    _require_throwaway_db(TIMESCALE_URL)
    eng = create_engine(TIMESCALE_URL)
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS timescaledb")
        conn.exec_driver_sql("DROP TABLE IF EXISTS temperature, sensor, server CASCADE")
    SQLModel.metadata.create_all(eng)
    ids = iter(range(1, 10_000_000))

    @event.listens_for(Temperature, "before_insert")
    def _id(mapper, connection, target):
        target.id = next(ids)

    try:
        with Session(eng) as s:
            s.add(_server())
            s.commit()
            now = datetime.now(UTC)
            s.add_all(
                Temperature(timestamp=now - timedelta(minutes=3 * i), server_serial="S1",
                            value=None if i % 17 == 0 else 20 + (i % 40) / 4)
                for i in range(0, 31 * 24 * 20)
            )
            s.commit()
            for minutes in (180, 1440, 10080, 43200):
                bucket = db.history_bucket_seconds(minutes)
                since = datetime.fromtimestamp(
                    int((now - timedelta(minutes=minutes)).timestamp()) // bucket * bucket, UTC)
                source = col(Temperature.server_serial) == "S1"
                ts = db.history_timescale(s, bucket, since, source)
                py = db.history_python(s, bucket, since, source)
                assert [p["timestamp"] for p in ts] == [p["timestamp"] for p in py], minutes
                for a, b in zip(ts, py, strict=True):
                    for k in ("value", "min", "max"):
                        assert a[k] == pytest.approx(b[k]), (minutes, k)
    finally:
        event.remove(Temperature, "before_insert", _id)

