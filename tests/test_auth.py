import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

import auth
import db
import main
from models import AuthSession, Server

REAL_AUTH = True
PASSWORD = "correct horse battery"


@pytest.fixture
def env(monkeypatch, tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(db, "engine", eng)
    monkeypatch.setattr(auth, "_failures", {})
    with Session(eng) as s:
        auth.set_password(s, "henrik", PASSWORD)
        s.add(Server(serial_number="S1", name="srv", ip="1.2.3.4", model="m", health="OK",
                     bios_version="1", manufacturer="Dell", power_state="On",
                     processor_model="p", memory="1", rack=1, position=0))
        s.commit()

    def override():
        with Session(eng) as s:
            yield s

    main.app.dependency_overrides[db.get_session] = override
    yield eng, TestClient(main.app)
    main.app.dependency_overrides.clear()


def login(client, password=PASSWORD, username="henrik"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_hash_is_salted_and_verifies():
    a, b = auth.hash_password("pw-one-two-three"), auth.hash_password("pw-one-two-three")
    assert a != b and "pw-one" not in a
    assert auth.verify_password("pw-one-two-three", a)
    assert not auth.verify_password("pw-one-two-four", a)
    assert not auth.verify_password("x", "garbage") and not auth.verify_password("x", "md5$aa$bb")


def test_short_password_rejected(env):
    eng, _ = env
    with Session(eng) as s, pytest.raises(ValueError):
        auth.set_password(s, "x", "short")


@pytest.mark.parametrize("method,path", [
    ("get", "/api/servers"), ("get", "/api/notifications"), ("get", "/api/credentials"),
    ("post", "/api/credentials"), ("get", "/api/ad-templates"), ("get", "/api/config-jobs"),
    ("post", "/api/config-jobs"), ("patch", "/api/servers/S1"), ("post", "/rack/create_zone/1"),
    ("put", "/api/notification/k/resolve"), ("get", "/api/auth/me"),
])
def test_everything_requires_login(env, method, path):
    _, client = env
    r = getattr(client, method)(path)
    assert r.status_code == 401 and r.json() == {"detail": "Not authenticated"}


def test_login_cookie_flags_and_session(env):
    eng, client = env
    r = login(client)
    assert r.status_code == 200 and r.json() == {"username": "henrik"}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" not in cookie
    assert client.get("/api/auth/me").json() == {"username": "henrik"}
    assert client.get("/api/servers").status_code == 200
    token = client.cookies[auth.COOKIE]
    with Session(eng) as s:
        stored = s.exec(select(AuthSession)).one()
        assert stored.token_hash != token and token not in stored.token_hash  # only a hash is kept
    https = TestClient(main.app, base_url="https://testserver")
    assert "secure" in login(https).headers["set-cookie"].lower()


def test_wrong_credentials_and_unknown_user_look_the_same(env):
    _, client = env
    a, b = login(client, "nope"), login(client, username="ghost")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()
    assert auth.COOKIE not in client.cookies


def test_logout_ends_the_session(env):
    eng, client = env
    login(client)
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    with Session(eng) as s:
        assert s.exec(select(AuthSession)).first() is None


def test_expired_session_is_rejected(env):
    from datetime import UTC, datetime, timedelta
    eng, client = env
    login(client)
    with Session(eng) as s:
        row = s.exec(select(AuthSession)).one()
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        s.add(row)
        s.commit()
    assert client.get("/api/auth/me").status_code == 401


def test_lockout_after_repeated_failures(env):
    _, client = env
    for _ in range(auth.MAX_FAILURES):
        assert login(client, "bad").status_code == 401
    r = login(client)  # even the right password is refused while locked
    assert r.status_code == 429 and r.headers["retry-after"] == str(auth.LOCKOUT_SECONDS)
    assert login(client, "bad", "other-user").status_code == 401  # other names are unaffected


def test_password_change_signs_everyone_out(env):
    eng, client = env
    login(client)
    with Session(eng) as s:
        auth.set_password(s, "henrik", "a brand new password")
    assert client.get("/api/auth/me").status_code == 401
    assert login(client).status_code == 401
    assert login(client, "a brand new password").status_code == 200


def test_bootstrap_admin(env, monkeypatch):
    eng, _ = env
    with Session(eng) as s:  # empty the table
        for t in s.exec(select(auth.AppUser)):
            s.delete(t)
        s.commit()
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    auth.bootstrap_admin()
    with Session(eng) as s:
        assert s.exec(select(auth.AppUser)).first() is None
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    auth.bootstrap_admin()
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setenv("ADMIN_USERNAME", "root")
    auth.bootstrap_admin()
    monkeypatch.setenv("ADMIN_PASSWORD", "something else entirely")
    auth.bootstrap_admin()  # does nothing once a user exists
    with Session(eng) as s:
        users = s.exec(select(auth.AppUser)).all()
        assert [u.username for u in users] == ["root"]
        assert auth.verify_password(PASSWORD, users[0].password_hash)
