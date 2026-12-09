import itertools
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, col, create_engine, select

import health_check
import notifications
from errors import DeviceError
from models import Notification, Sensor, Server, Temperature


_ids = itertools.count(1)


@event.listens_for(Temperature, "before_insert")
def _assign_temperature_id(mapper, connection, target):
    # Temperature has a composite PK (Timescale hypertable); SQLite can't
    # autoincrement it, so assign ids by hand in tests.
    if target.id is None:
        target.id = next(_ids)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(health_check, "engine", eng)
    monkeypatch.setattr(notifications, "engine", eng)
    return eng


def make_server(serial="S1", rack=1):
    return Server(
        serial_number=serial, name=f"srv{serial}", ip="1.1.1.1", model="m",
        health="OK", bios_version="1", manufacturer="x", power_state="On",
        processor_model="p", memory="1", rack=rack, position=1, zone=1,
    )


def make_sensor(sensor_id, zone, rack=1):
    return Sensor(
        sensor_id=sensor_id, ip="2.2.2.2", location="l", rack=rack,
        serial=sensor_id, firmware="1", position=zone, zone=zone,
    )


def add_temps(session, sensor_id, values):
    now = datetime.now(UTC)
    for i, v in enumerate(values):
        session.add(Temperature(
            sensor_id=sensor_id, value=v,
            timestamp=now - timedelta(seconds=30 - i * 10),
        ))
    session.commit()


def notes(engine, key):
    with Session(engine) as s:
        return s.exec(select(Notification).where(col(Notification.key) == key)).all()


def test_server_alert_resolves_after_recovery(engine, monkeypatch):
    with Session(engine) as s:
        s.add(make_server())
        s.commit()
    key = health_check.server_health_key(make_server())

    state = {"health": "Critical"}
    monkeypatch.setattr(health_check, "get_server_health", lambda ip: state["health"])
    monkeypatch.setattr(health_check, "get_server_temperature", lambda ip: 25.0)
    monkeypatch.setattr(health_check, "get_sensors_db", lambda *a: [])

    health_check.health_check_runner()
    health_check.health_check_runner()  # no duplicate alert
    n = notes(engine, key)
    assert len(n) == 1 and n[0].resolved_at is None

    state["health"] = "OK"
    health_check.health_check_runner()
    assert notes(engine, key)[0].resolved_at is not None


def test_unreachable_server_stays_alerting(engine, monkeypatch):
    with Session(engine) as s:
        s.add(make_server())
        s.commit()

    def boom(ip):
        raise DeviceError("down")

    monkeypatch.setattr(health_check, "get_server_health", boom)
    monkeypatch.setattr(health_check, "get_server_temperature", boom)
    health_check.health_check_runner()
    health_check.health_check_runner()
    n = notes(engine, health_check.server_health_key(make_server()))
    assert len(n) == 1 and n[0].resolved_at is None


def test_airflow_alert_resolves_when_temperature_stabilises(engine):
    with Session(engine) as s:
        low, high = make_sensor("low", 1), make_sensor("high", 2)
        s.add(low)
        s.add(high)
        s.commit()
        add_temps(s, "low", [20, 22, 25])      # +5
        add_temps(s, "high", [20, 20, 20.2])   # stable
        sensors = [low, high]
        key = "airflow:sensorlow:rack1"

        health_check.air_flow_blocked(sensors)
        n = notes(engine, key)
        assert len(n) == 1 and n[0].resolved_at is None
        assert notes(engine, "airflow:sensorhigh:rack1") == []

        # temperature levels off: wipe history, add flat readings
        for t in s.exec(select(Temperature).where(Temperature.sensor_id == "low")).all():
            s.delete(t)
        s.commit()
        add_temps(s, "low", [25, 25, 25.1])

        health_check.air_flow_blocked(sensors)
        assert notes(engine, key)[0].resolved_at is not None


def test_airflow_alert_resolves_when_zone_above_also_rises(engine):
    with Session(engine) as s:
        low, high = make_sensor("low", 1), make_sensor("high", 2)
        s.add(low)
        s.add(high)
        s.commit()
        add_temps(s, "low", [20, 22, 25])
        add_temps(s, "high", [20, 20, 20])
        health_check.air_flow_blocked([low, high])
        key = "airflow:sensorlow:rack1"
        assert notes(engine, key)[0].resolved_at is None

        add_temps(s, "high", [24, 26, 28])  # whole rack heating: not a blockage
        health_check.air_flow_blocked([low, high])
        assert notes(engine, key)[0].resolved_at is not None


def test_runner_resolves_airflow_for_sensor_that_stopped_rising(engine, monkeypatch):
    """Regression: the runner used to pass only still-rising sensors to
    air_flow_blocked, so a recovered sensor's alert was never resolved."""
    with Session(engine) as s:
        s.add(make_sensor("low", 1))
        s.add(make_sensor("high", 2))
        s.commit()
        add_temps(s, "low", [20, 22, 25])
        add_temps(s, "high", [20, 20, 20])
        health_check.air_flow_blocked(s.exec(select(Sensor)).all())

    monkeypatch.setattr(health_check, "get_servers_db", lambda *a: [])
    readings = {"low": 25.0, "high": 20.0}
    monkeypatch.setattr(health_check, "get_sensor_temp", lambda ip: readings["low"])
    # Flat history for the low sensor so the rise is gone.
    with Session(engine) as s:
        for t in s.exec(select(Temperature)).all():
            s.delete(t)
        s.commit()
        add_temps(s, "low", [25, 25, 25])
        add_temps(s, "high", [20, 20, 20])

    health_check.health_check_runner()
    assert notes(engine, "airflow:sensorlow:rack1")[0].resolved_at is not None
