import pytest
from sqlmodel import Session, SQLModel, create_engine

import seed
from models import Sensor, Server

SYSTEM = {"SerialNumber": "S1", "Name": "/redfish/v1/Systems/1", "Model": "m"}


@pytest.fixture
def engine(monkeypatch):
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(seed, "engine", eng)
    monkeypatch.setattr(seed, "create_db_and_tables", lambda: None)
    monkeypatch.setattr(seed, "SERVERS", [("1.1.1.1", 1, 0)])
    monkeypatch.setattr(seed, "fetch_system", lambda ip: dict(SYSTEM))
    monkeypatch.setattr(seed, "seed_sensors", lambda session: None)
    return eng


def test_reseeding_keeps_user_edits(engine):
    seed.main()
    with Session(engine) as s:
        server = s.get(Server, "S1")
        assert (server.name, server.rack, server.position) == ("/redfish/v1/Systems/1", 1, 0)
        server.name, server.rack, server.position = "web-01", 2, 5
        s.add(server)
        s.commit()

    seed.main()

    with Session(engine) as s:
        server = s.get(Server, "S1")
        assert (server.name, server.rack, server.position) == ("web-01", 2, 5)


def test_reseeding_sensors_keeps_user_edits(monkeypatch):
    eng = create_engine("sqlite://")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(seed, "SENSORS", [("2.2.2.2", 1, 1)])
    monkeypatch.setattr(seed, "fetch_sensor", lambda ip, path: {"sensor_id": "T1", "location": "sensor-1"})
    with Session(eng) as s:
        seed.seed_sensors(s)
        s.commit()
        sensor = s.get(Sensor, "T1")
        sensor.location, sensor.zone = "Cold aisle", 3
        s.add(sensor)
        s.commit()
        seed.seed_sensors(s)
        s.commit()
        s.refresh(sensor)
        assert (sensor.location, sensor.zone) == ("Cold aisle", 3)
