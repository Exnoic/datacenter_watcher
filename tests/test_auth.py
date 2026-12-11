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
    monkeypatch.setattr(auth, "_hits", {})
    monkeypatch.setattr(auth, "COOKIE_SECURE", False)  # TestClient talks plain http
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
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/auth/me").json() == {"username": "henrik"}
    assert client.get("/api/servers").status_code == 200
    token = client.cookies[auth.COOKIE]
    with Session(eng) as s:
        stored = s.exec(select(AuthSession)).one()
        assert stored.token_hash != token and token not in stored.token_hash  # only a hash is kept


def test_cookie_is_secure_by_default_even_when_the_proxy_hides_https(env, monkeypatch):
    _, client = env
    monkeypatch.setattr(auth, "COOKIE_SECURE", True)  # the default; request scheme is plain http here
    assert "secure" in login(client).headers["set-cookie"].lower()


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


def test_successful_login_resets_the_failure_count(env):
    _, client = env
    for _ in range(auth.MAX_FAILURES - 1):
        login(client, "bad")
    assert login(client).status_code == 200
    for _ in range(auth.MAX_FAILURES - 1):  # would lock if the success had not cleared the count
        assert login(client, "bad").status_code == 401
    assert login(client).status_code == 200


def test_parallel_guesses_cannot_slip_past_the_limit(env):
    import threading
    _, client = env
    codes = []

    def guess():
        codes.append(login(client, "wrong").status_code)

    threads = [threading.Thread(target=guess) for _ in range(30)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert codes.count(401) == auth.MAX_FAILURES and codes.count(429) == 30 - auth.MAX_FAILURES


def test_lockout_is_per_client_ip_so_an_attacker_cannot_lock_out_the_admin(env):
    _, client = env
    for _ in range(auth.MAX_FAILURES):
        login(client, "bad")  # attacker, from "testclient"
    assert login(client).status_code == 429
    elsewhere = TestClient(main.app, client=("203.0.113.9", 5000))
    assert login(elsewhere).status_code == 200


def test_overall_per_username_and_per_ip_limits(env, monkeypatch):
    _, client = env
    monkeypatch.setattr(auth, "MAX_PER_USER", 3)
    for i in range(3):
        assert login(TestClient(main.app, client=(f"198.51.100.{i}", 1)), "bad").status_code == 401
    assert login(TestClient(main.app, client=("198.51.100.99", 1)), "bad").status_code == 429
    monkeypatch.setattr(auth, "MAX_PER_USER", 100)
    monkeypatch.setattr(auth, "MAX_PER_IP", 2)
    login(client, "bad", "a"); login(client, "bad", "b")  # noqa: E702
    assert login(client, "bad", "c").status_code == 429


def test_failure_map_does_not_grow_without_bound(env, monkeypatch):
    _, client = env
    monkeypatch.setattr(auth, "MAX_PER_IP", 10_000)
    clock = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: clock[0])
    for i in range(300):
        login(client, "bad", f"user{i}")
    clock[0] += auth.LOCKOUT_SECONDS + 1
    login(client, "bad", "one-more")
    assert len(auth._hits) < 20


def test_scrypt_concurrency_is_capped(env, monkeypatch):
    _, client = env
    monkeypatch.setattr(auth, "_hash_slots", __import__("threading").BoundedSemaphore(0))
    real = auth._hash_slots.acquire
    monkeypatch.setattr(auth._hash_slots, "acquire", lambda timeout=None: real(timeout=0.01))
    r = login(client)
    assert r.status_code == 503 and r.headers["retry-after"] == "5"


def test_unknown_user_still_costs_a_hash(env, monkeypatch):
    _, client = env
    calls = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda p, h: calls.append(h) or real(p, h))
    login(client, username="ghost")
    assert calls == [auth._DUMMY_HASH]


def test_password_hash_scheme_is_checked():
    _, salt, digest = auth.hash_password("pw-one-two-three").split("$")
    assert auth.verify_password("pw-one-two-three", f"scrypt${salt}${digest}")
    assert not auth.verify_password("pw-one-two-three", f"md5${salt}${digest}")


def test_expired_sessions_are_purged_at_login(env):
    from datetime import UTC, datetime, timedelta
    eng, client = env
    with Session(eng) as s:
        s.add(AuthSession(token_hash="old", user_id=1, expires_at=datetime.now(UTC) - timedelta(hours=1)))
        s.commit()
    login(client)
    with Session(eng) as s:
        assert s.get(AuthSession, "old") is None


def test_session_of_a_deleted_user_is_rejected(env):
    eng, client = env
    login(client)
    with Session(eng) as s:
        for u in s.exec(select(auth.AppUser)):
            s.delete(u)
        s.commit()
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/servers").status_code == 401


def test_cross_origin_writes_are_refused(env):
    _, client = env
    login(client)
    evil = {"Origin": "https://evil.example.com"}
    assert client.post("/api/auth/logout", headers=evil).status_code == 403
    assert client.delete("/api/credentials/1", headers=evil).status_code == 403
    assert client.post("/rack/create_zone/1", headers=evil).status_code == 403
    assert client.patch("/api/servers/S1", json={"name": "x"}, headers=evil).status_code == 403  # main api router
    assert client.put("/api/notification/k/resolve", headers=evil).status_code == 403
    assert login(client).status_code == 200  # still logged in: that refused logout did nothing
    same = {"Origin": "http://testserver"}
    assert client.delete("/api/credentials/1", headers=same).status_code == 404  # passes the guard
    assert client.get("/api/servers", headers=evil).status_code == 200  # reads are not state changes


def test_docs_and_schema_need_login(env):
    _, client = env
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
    assert client.get("/api/openapi.json").status_code == 401
    login(client)
    assert "/api/config-jobs" in client.get("/api/openapi.json").json()["paths"]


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
