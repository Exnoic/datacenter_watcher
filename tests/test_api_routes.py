import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

import db
import main
from errors import ConnectionFailed
from models import Sensor, Server


@pytest.fixture
def client(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        s.add(Server(serial_number="S1", name="srv", ip="1.2.3.4", model="m", health="OK",
                     bios_version="1", manufacturer="Dell", power_state="On",
                     processor_model="p", memory="1", rack=1, position=0))
        s.add(Sensor(sensor_id="T1", ip="5.6.7.8", location="top", rack=1, position=0))
        s.commit()

    def override():
        with Session(eng) as s:
            yield s

    main.app.dependency_overrides[db.get_session] = override
    yield TestClient(main.app)  # no `with`: skips lifespan (scheduler, migrations)
    main.app.dependency_overrides.clear()


SNAPSHOT = {
    "health": "OK",
    "thermal": {
        "Temperatures": [{"Name": "Inlet", "ReadingCelsius": 24.5, "PhysicalContext": "Intake",
                          "Status": {"State": "Enabled", "Health": "OK"}, "@odata.id": "/x"}],
        "Fans": [{"Name": "Fan 1", "Reading": 40, "ReadingUnits": "Percent", "Status": {}}],
        "Redundancy": [{"Name": "Fan Redundancy", "Mode": "N+1", "Status": {"Health": "OK"}}],
    },
    "power": {
        "PowerSupplies": [{"Name": "PSU1", "PowerOutputWatts": 120.0, "Status": {"Health": "OK"}}],
        "Voltages": [{"Name": "12V"}],
        "Redundancy": [],
    },
}


def test_sensors_returns_shaped_readings_without_raw_redfish(client, monkeypatch):
    monkeypatch.setattr(main, "get_server_snapshot", lambda ip, retries=3: SNAPSHOT)

    body = client.get("/api/servers/S1/sensors").json()

    assert body["temperatures"] == [{"name": "Inlet", "celsius": 24.5, "context": "Intake",
                                     "status": {"state": "Enabled", "health": "OK"}}]
    assert body["fans"][0]["units"] == "Percent"
    assert body["power_supplies"][0]["output_watts"] == 120.0
    assert [r["name"] for r in body["redundancy"]] == ["Fan Redundancy"]
    assert "voltages" not in body


def test_sensors_unknown_server_is_404(client):
    assert client.get("/api/servers/nope/sensors").status_code == 404


def test_sensors_bmc_failure_maps_to_device_error_status(client, monkeypatch):
    def boom(ip, retries=3):
        raise ConnectionFailed(ip)

    monkeypatch.setattr(main, "get_server_snapshot", boom)

    assert client.get("/api/servers/S1/sensors").status_code == 503


@pytest.mark.parametrize("path", ["/api/servers/nope/history", "/api/sensors/nope/history"])
def test_history_unknown_source_is_404(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("minutes", [0, -5, 43201])
def test_history_rejects_out_of_range_minutes(client, minutes):
    assert client.get(f"/api/servers/S1/history?minutes={minutes}").status_code == 422


def test_history_for_known_source_is_empty_list_without_readings(client):
    assert client.get("/api/servers/S1/history").json() == []
    assert client.get("/api/sensors/T1/history").json() == []


def test_create_zone_rejects_non_numeric_rack(client):
    assert client.post("/rack/create_zone/abc").status_code == 422


def test_create_zone_assigns_zones_for_numeric_rack(client):
    assert client.post("/rack/create_zone/1").status_code == 200


def test_history_accepts_30_days_and_rejects_more(client):
    assert client.get("/api/servers/S1/history?minutes=43200").status_code == 200
    assert client.get("/api/sensors/T1/history?minutes=43200").status_code == 200
    assert client.get("/api/servers/S1/history?minutes=43201").status_code == 422
    assert client.get("/api/servers/NOPE/history?minutes=60").status_code == 404
