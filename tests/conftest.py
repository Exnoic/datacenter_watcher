import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

import auth
import db
import main
from models import AppUser, Sensor, Server


@pytest.fixture(autouse=True)
def logged_in(request):
    """API tests run as a logged-in user; a module sets REAL_AUTH = True to test login itself."""
    if getattr(request.module, "REAL_AUTH", False):
        yield
        return
    main.app.dependency_overrides[auth.current_user] = lambda: AppUser(
        id=1, username="tester", password_hash="x")
    yield
    main.app.dependency_overrides.pop(auth.current_user, None)


@pytest.fixture
def client(tmp_path):
    """Test client on a throwaway SQLite db seeded with one server (S1) and one sensor (T1)."""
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
