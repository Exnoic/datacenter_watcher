import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

import db
import health_check
import main
import notifications
import thresholds
from models import AlertSettings, Notification, Sensor, Server
from poller import CONFIRM_POLLS, Observation
from test_auto_resolve import add_temps, make_sensor, notes  # noqa: F401  (also registers the id hook)
from test_poller import Env, server
from thresholds import AlertRules, load_rules

# -- poller: server temperature alert ------------------------------------------


def hot(temp):
    return Observation(temperature=temp)


def raise_alert(env, srv, temp):
    for _ in range(CONFIRM_POLLS):
        env.poll(srv, hot(temp))


def test_default_limit_is_32_and_limit_is_exclusive():
    e, s = Env(), server()
    raise_alert(e, s, 32.0)
    assert e.sent == []
    raise_alert(e, s, 32.1)
    assert e.sent == ["server_fault:S1:temperature"]


def test_own_threshold_overrides_default():
    e, s = Env(), server()
    s.temp_threshold = 25.0
    raise_alert(e, s, 26.0)
    assert e.sent == ["server_fault:S1:temperature"]
    s2 = server("S2")
    s2.temp_threshold = 40.0
    raise_alert(e, s2, 35.0)
    assert e.sent == ["server_fault:S1:temperature"]


def test_alert_resolves_after_cooling_and_follows_threshold_change():
    e, s = Env(), server()
    raise_alert(e, s, 33.0)
    for _ in range(2):
        e.poll(s, hot(33.0))
    s.temp_threshold = 35.0  # raised limit: 33 °C is now fine
    for _ in range(2):
        e.poll(s, hot(33.0))
    assert e.resolved == ["server_fault:S1:temperature"]


def test_missing_reading_neither_raises_nor_clears():
    e, s = Env(), server()
    raise_alert(e, s, 40.0)
    for _ in range(5):
        e.poll(s, Observation(temperature=None))
    assert e.resolved == []


def test_disabled_temperature_alerts_resolve_and_do_not_raise():
    e, s = Env(), server()
    raise_alert(e, s, 40.0)
    e.rules = AlertRules(temperature_enabled=False)
    for _ in range(2):
        e.poll(s, hot(40.0))
    assert e.resolved == ["server_fault:S1:temperature"]
    e2 = Env()
    e2.rules = AlertRules(temperature_enabled=False)
    raise_alert(e2, server(), 50.0)
    assert e2.sent == []


def test_global_default_change_applies():
    e, s = Env(), server()
    e.rules = AlertRules(default_temp_threshold=20.0)
    raise_alert(e, s, 21.0)
    assert e.sent == ["server_fault:S1:temperature"]


# -- sensors: temperature alert and airflow rules ------------------------------


@pytest.fixture
def engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(health_check, "engine", eng)
    monkeypatch.setattr(notifications, "engine", eng)
    monkeypatch.setattr(thresholds, "engine", eng)
    thresholds.invalidate_cache()
    return eng


def test_sensor_temperature_alert_lifecycle(engine):
    with Session(engine) as s:
        sensor = make_sensor("A", 1)
        s.add(sensor)
        s.commit()
        key = "temperature:sensorA"
        rules = AlertRules()

        add_temps(s, "A", [31.0])
        health_check.sensor_temperature_alerts(s, [sensor], rules)
        assert notes(engine, key) == []

        add_temps(s, "A", [33.0])
        health_check.sensor_temperature_alerts(s, [sensor], rules)
        n = notes(engine, key)
        assert len(n) == 1 and n[0].kind == "temperature" and n[0].resolved_at is None

        add_temps(s, "A", [None])  # offline: unchanged
        health_check.sensor_temperature_alerts(s, [sensor], rules)
        assert notes(engine, key)[0].resolved_at is None

        sensor.temp_threshold = 35.0
        add_temps(s, "A", [33.0])
        health_check.sensor_temperature_alerts(s, [sensor], rules)
        assert notes(engine, key)[0].resolved_at is not None


def test_sensor_temperature_alert_disabled_resolves(engine):
    with Session(engine) as s:
        sensor = make_sensor("A", 1)
        s.add(sensor)
        s.commit()
        add_temps(s, "A", [40.0])
        health_check.sensor_temperature_alerts(s, [sensor], AlertRules())
        health_check.sensor_temperature_alerts(s, [sensor], AlertRules(temperature_enabled=False))
        assert notes(engine, "temperature:sensorA")[0].resolved_at is not None


def test_airflow_rise_delta_and_enabled_are_configurable(engine):
    with Session(engine) as s:
        low, high = make_sensor("low", 1), make_sensor("high", 2)
        s.add(low)
        s.add(high)
        s.commit()
        add_temps(s, "low", [20, 21, 22])  # +2
        add_temps(s, "high", [20, 20, 20])
        key = "airflow:sensorlow:rack1"
        health_check.air_flow_blocked([low, high], AlertRules())  # default delta 3: quiet
        assert notes(engine, key) == []
        health_check.air_flow_blocked([low, high], AlertRules(airflow_rise_delta=1.5))
        assert notes(engine, key)[0].resolved_at is None
        health_check.air_flow_blocked([low, high], AlertRules(airflow_enabled=False))
        assert notes(engine, key)[0].resolved_at is not None


def test_load_rules_defaults_without_row_and_reads_row(engine):
    with Session(engine) as s:
        assert load_rules(s) == AlertRules()
        s.add(AlertSettings(id=1, default_temp_threshold=28, airflow_rise_delta=2, airflow_enabled=False))
        s.commit()
        assert load_rules(s) == AlertRules(28, True, False, 2)


# -- API -----------------------------------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'a.db'}")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(thresholds, "engine", eng)
    thresholds.invalidate_cache()
    with Session(eng) as s:
        for serial in ("S1", "S2"):
            s.add(Server(serial_number=serial, name=serial, ip="1.1.1.1", model="m", health="OK",
                         bios_version="1", manufacturer="x", power_state="On", processor_model="p",
                         memory="1", rack=1, position=int(serial[1])))
        s.add(Sensor(sensor_id="T1", ip="2.2.2.2", location="top", rack=1, position=0))
        s.commit()

    def override():
        with Session(eng) as s:
            yield s

    main.app.dependency_overrides[db.get_session] = override
    yield TestClient(main.app), eng
    main.app.dependency_overrides.clear()


def limits(eng, model):
    pk = "serial_number" if model is Server else "sensor_id"
    with Session(eng) as s:
        return {getattr(d, pk): d.temp_threshold for d in s.exec(select(model)).all()}


def test_servers_expose_threshold_null_by_default(client):
    c, _ = client
    assert all(s["temp_threshold"] is None for s in c.get("/api/servers").json())


def test_bulk_set_and_reset_servers(client):
    c, eng = client
    r = c.put("/api/servers/temp-threshold", json={"ids": ["S1", "S2"], "threshold": 27.5})
    assert r.status_code == 200 and r.json() == {"updated": 2}
    assert limits(eng, Server) == {"S1": 27.5, "S2": 27.5}
    c.put("/api/servers/temp-threshold", json={"ids": ["S1"], "threshold": None})
    assert limits(eng, Server) == {"S1": None, "S2": 27.5}


def test_bulk_set_is_all_or_nothing(client):
    c, eng = client
    r = c.put("/api/servers/temp-threshold", json={"ids": ["S1", "nope"], "threshold": 30})
    assert r.status_code == 404 and "nope" in r.json()["detail"]
    assert limits(eng, Server) == {"S1": None, "S2": None}


@pytest.mark.parametrize("body", [
    {"ids": ["S1"], "threshold": 9.9}, {"ids": ["S1"], "threshold": 60.1},
    {"ids": ["S1"], "threshold": "hot"}, {"ids": ["S1"]}, {"ids": [], "threshold": 30},
    {"ids": ["S1"], "threshold": 30, "x": 1},
])
def test_bulk_set_validates(client, body):
    c, eng = client
    assert c.put("/api/servers/temp-threshold", json=body).status_code == 422
    assert limits(eng, Server) == {"S1": None, "S2": None}


def test_bulk_set_sensors(client):
    c, eng = client
    assert c.put("/api/sensors/temp-threshold", json={"ids": ["T1"], "threshold": 24}).status_code == 200
    assert limits(eng, Sensor) == {"T1": 24}
    assert c.put("/api/sensors/temp-threshold", json={"ids": ["S1"], "threshold": 24}).status_code == 404


def test_settings_defaults_and_update(client):
    c, _ = client
    body = c.get("/api/settings").json()
    assert body["default_temp_threshold"] == 32 and body["airflow_rise_delta"] == 3
    assert body["temperature_enabled"] and body["airflow_enabled"]
    new = {"default_temp_threshold": 30, "temperature_enabled": False, "airflow_enabled": True,
           "airflow_rise_delta": 2.5}
    assert c.put("/api/settings", json=new).status_code == 200
    got = c.get("/api/settings").json()
    assert {k: got[k] for k in new} == new
    assert thresholds.current_rules() == AlertRules(30, False, True, 2.5)


@pytest.mark.parametrize("patch", [
    {"default_temp_threshold": 5}, {"default_temp_threshold": 99}, {"airflow_rise_delta": 0},
    {"airflow_rise_delta": 50}, {"temperature_enabled": "maybe"},
])
def test_settings_validate(client, patch):
    c, _ = client
    good = {"default_temp_threshold": 32, "temperature_enabled": True, "airflow_enabled": True,
            "airflow_rise_delta": 3}
    assert c.put("/api/settings", json={**good, **patch}).status_code == 422


def test_temperature_alert_is_auto_managed_warning():
    assert notifications.classify_key("server_fault:S1:temperature") == ("temperature", "warning")
    assert notifications.classify_key("temperature:sensorA") == ("temperature", "warning")
    assert notifications.is_auto_managed("temperature")
