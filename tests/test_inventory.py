import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

import inventory
import main
from db import get_session
from health_check import airflow_key
from models import Notification, Sensor, Server
from poller import server_health_key


@pytest.fixture
def client():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        for serial, pos in (("S1", 0), ("S2", 1)):
            s.add(Server(serial_number=serial, name=f"redfish-{serial}", ip="x", model="m",
                         health="OK", bios_version="1", manufacturer="d", power_state="On",
                         processor_model="p", memory="1", rack=1, position=pos, zone=1))
        s.add(Sensor(sensor_id="T1", ip="y", location="old", rack=1, position=1, zone=1))
        s.add(Notification(key="server_health:redfish-S1:rack1", message="bad"))
        s.add(Notification(key="airflow:sensorT1:rack1", message="hot"))
        s.commit()

    def override():
        with Session(eng) as s:
            yield s

    main.app.dependency_overrides[get_session] = override
    yield TestClient(main.app), eng
    main.app.dependency_overrides.clear()


def test_rename_server_trims_and_persists(client):
    c, eng = client
    r = c.patch("/api/servers/S1", json={"name": "  web-01 "})
    assert r.status_code == 200 and r.json()["name"] == "web-01"
    with Session(eng) as s:
        assert s.get(Server, "S1").name == "web-01"


def test_partial_update_leaves_other_fields(client):
    c, _ = client
    r = c.patch("/api/servers/S1", json={"zone": 2}).json()
    assert (r["zone"], r["name"], r["rack"], r["position"]) == (2, "redfish-S1", 1, 0)


@pytest.mark.parametrize("body", [
    {"name": "   "}, {"name": "x" * 101}, {"rack": -1}, {"position": -1},
    {"serial_number": "new"}, {"ip": "1.2.3.4"},
    {"position": 9_999_999_999}, {"rack": 10_000}, {"zone": 1000},  # would overflow / be absurd
])
def test_invalid_server_update_rejected(client, body):
    c, _ = client
    assert c.patch("/api/servers/S1", json=body).status_code == 422


def test_position_conflict_is_409_and_unchanged(client):
    c, eng = client
    assert c.patch("/api/servers/S1", json={"position": 1}).status_code == 409
    with Session(eng) as s:
        assert s.get(Server, "S1").position == 0


def test_moving_to_free_slot_in_other_rack_allowed(client):
    c, _ = client
    assert c.patch("/api/servers/S1", json={"rack": 2, "position": 1}).status_code == 200


def test_unknown_ids_404(client):
    c, _ = client
    assert c.patch("/api/servers/nope", json={"name": "a"}).status_code == 404
    assert c.patch("/api/sensors/nope", json={"location": "a"}).status_code == 404


def test_edit_sensor(client):
    c, _ = client
    r = c.patch("/api/sensors/T1", json={"location": "Cold aisle", "zone": 3})
    assert r.status_code == 200 and (r.json()["location"], r.json()["zone"]) == ("Cold aisle", 3)
    assert c.patch("/api/sensors/T1", json={"location": ""}).status_code == 422


def test_null_fields_are_left_unchanged(client):
    c, _ = client
    r = c.patch("/api/servers/S1", json={"name": None, "zone": 4}).json()
    assert (r["name"], r["zone"]) == ("redfish-S1", 4)


def test_lost_slot_race_is_409_and_rolled_back(client, monkeypatch):
    """The pre-check passes but the unique constraint still rejects the commit."""
    c, eng = client
    monkeypatch.setattr(inventory, "_check_free", lambda *a: None)
    r = c.patch("/api/servers/S1", json={"name": "web-01", "position": 1})
    assert r.status_code == 409
    with Session(eng) as s:
        assert (s.get(Server, "S1").name, s.get(Server, "S1").position) == ("redfish-S1", 0)
        assert "server_health:redfish-S1:rack1" in {n.key for n in s.exec(select(Notification)).all()}


def test_rename_and_move_keep_active_alert_attached(client):
    c, eng = client
    c.patch("/api/servers/S1", json={"name": "web-01", "rack": 2})
    c.patch("/api/sensors/T1", json={"rack": 2})
    with Session(eng) as s:
        keys = {n.key for n in s.exec(select(Notification)).all()}
        expected = {server_health_key(s.get(Server, "S1")), airflow_key(s.get(Sensor, "T1"))}
    assert keys == expected
    assert "web-01" in server_health_key(Server(serial_number="x", name="web-01", rack=2))
