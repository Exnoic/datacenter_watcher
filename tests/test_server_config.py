import threading
import time

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from redfish.rest.v1 import JsonDecodingError
from sqlmodel import Session, SQLModel, create_engine, select

import auth
import config_jobs
import db
import main
import redfish_api
import redfish_config
import secrets_store
from errors import AuthFailed
from models import ConfigJob, Credential, Sensor, Server
from passwordgen import SYMBOLS, generate_password
from redfish_config import (
    BmcConfig,
    ConfigError,
    Network,
    host_of,
    secure_url,
    validate_network,
    verify_network,
    with_port,
)
from tests.fake_bmc import FakeBmc, serve


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("CREDENTIAL_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(redfish_api, "BMC_AUTH", "basic")
    monkeypatch.setattr(redfish_api, "BMC_TIMEOUT", 2.0)
    monkeypatch.setattr(config_jobs, "VERIFY_TIMEOUT", 4.0)
    monkeypatch.setattr(redfish_config, "INSECURE", True)  # fake BMCs speak http + basic auth


@pytest.fixture
def env(monkeypatch, tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")  # file db: workers need own connections
    SQLModel.metadata.create_all(eng)
    monkeypatch.setattr(db, "engine", eng)

    def override():
        with Session(eng) as s:
            yield s

    main.app.dependency_overrides[db.get_session] = override
    config_jobs.start()
    yield eng, TestClient(main.app)
    config_jobs.stop(wait=True)
    main.app.dependency_overrides.clear()


def add_server(eng, serial: str, ip: str, pos: int = 0):
    with Session(eng) as s:
        s.add(Server(serial_number=serial, name=serial, ip=ip, model="m", health="OK",
                     bios_version="1", manufacturer="x", power_state="On",
                     processor_model="p", memory="1", rack=1, position=pos))
        s.commit()


def wait_done(client, job_ids, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        jobs = [client.get(f"/api/config-jobs/{j}").json() for j in job_ids]
        if all(j["status"] in ("succeeded", "failed") for j in jobs):
            return jobs
        time.sleep(0.05)
    raise AssertionError(f"jobs did not finish: {jobs}")


GROUPS = [{"name": "DC-Admins", "role": "Administrator"}, {"name": "DC-Ops", "role": "Operator"}]


# -- password generator / secrets -------------------------------------------------


def test_generated_password_meets_policy():
    for length in (12, 20, 39):
        pw = generate_password(length)
        assert len(pw) == length
        assert any(c.islower() for c in pw) and any(c.isupper() for c in pw)
        assert any(c.isdigit() for c in pw) and any(c in SYMBOLS for c in pw)
    assert generate_password() != generate_password()
    # no fixed layout: every class shows up in the first position over many samples
    firsts = {tuple(c.islower() for c in generate_password()[:4]) for _ in range(200)}
    assert len(firsts) > 1
    leading = [generate_password()[0] for _ in range(400)]
    assert any(c.isupper() for c in leading) and any(c.isdigit() for c in leading)
    assert any(c.islower() for c in leading) and any(c in SYMBOLS for c in leading)
    assert generate_password(20, symbols=False).isalnum()
    for bad in (11, 40):
        with pytest.raises(ValueError):
            generate_password(bad)


def test_encrypt_roundtrip_and_wrong_key(monkeypatch):
    token = secrets_store.encrypt("hunter2")
    assert "hunter2" not in token and secrets_store.decrypt(token) == "hunter2"
    monkeypatch.setenv("CREDENTIAL_KEY", Fernet.generate_key().decode())
    with pytest.raises(secrets_store.SecretsError):
        secrets_store.decrypt(token)
    monkeypatch.delenv("CREDENTIAL_KEY")
    with pytest.raises(secrets_store.SecretsError):
        secrets_store.encrypt("x")


# -- credentials and templates API ---------------------------------------------------


def test_no_response_contains_a_password_field(env):
    _, client = env
    created = client.post("/api/credentials", json={"name": "a", "username": "u", "password": "pw-1"})
    cid = created.json()["id"]
    updated = client.put(f"/api/credentials/{cid}", json={"password": "pw-2"})
    for body in (created.json(), updated.json(), client.get("/api/credentials").json()[0]):
        assert set(body) == {"id", "name", "username", "created_at"}


def test_missing_key_is_503_not_500(env, monkeypatch):
    _, client = env
    monkeypatch.delenv("CREDENTIAL_KEY")
    r = client.post("/api/credentials", json={"name": "a", "username": "u", "password": "p"})
    assert r.status_code == 503 and "CREDENTIAL_KEY" in r.json()["detail"]
    monkeypatch.setenv("CREDENTIAL_KEY", Fernet.generate_key().decode())
    cid = client.post("/api/credentials", json={"name": "a", "username": "u", "password": "p"}).json()["id"]
    monkeypatch.delenv("CREDENTIAL_KEY")
    assert client.put(f"/api/credentials/{cid}", json={"password": "q"}).status_code == 503


def test_credentials_never_expose_password(env):
    eng, client = env
    r = client.post("/api/credentials", json={"name": "lab", "username": "root", "password": "s3cret!"})
    assert r.status_code == 201
    assert "password" not in r.json() and "s3cret" not in r.text
    assert "s3cret" not in client.get("/api/credentials").text
    with Session(eng) as s:
        row = s.exec(select(Credential)).one()
        assert "s3cret" not in row.password_enc
        assert secrets_store.decrypt(row.password_enc) == "s3cret!"
    assert client.post("/api/credentials", json={"name": "lab", "username": "u", "password": "p"}).status_code == 409
    cid = r.json()["id"]
    assert client.put(f"/api/credentials/{cid}", json={"password": "new"}).status_code == 200
    assert client.delete(f"/api/credentials/{cid}").status_code == 204
    assert client.delete(f"/api/credentials/{cid}").status_code == 404


def test_generate_password_endpoint(env):
    _, client = env
    assert len(client.post("/api/credentials/generate-password").json()["password"]) == 20
    r = client.post("/api/credentials/generate-password", json={"length": 16})
    assert len(r.json()["password"]) == 16
    assert client.post("/api/credentials/generate-password", json={"length": 5}).status_code == 422


def test_template_crud_and_validation(env):
    _, client = env
    r = client.post("/api/ad-templates", json={"name": "ops", "groups": GROUPS})
    assert r.status_code == 201
    tid = r.json()["id"]
    assert client.post("/api/ad-templates", json={"name": "ops", "groups": []}).status_code == 409
    bad_role = [{"name": "g", "role": "Root"}]
    assert client.post("/api/ad-templates", json={"name": "x", "groups": bad_role}).status_code == 422
    dup = [{"name": "G", "role": "Operator"}, {"name": "g", "role": "ReadOnly"}]
    assert client.post("/api/ad-templates", json={"name": "x", "groups": dup}).status_code == 422
    r = client.put(f"/api/ad-templates/{tid}", json={"name": "ops2", "groups": GROUPS[:1]})
    assert r.json() == {"id": tid, "name": "ops2", "groups": GROUPS[:1]}
    assert [t["name"] for t in client.get("/api/ad-templates").json()] == ["ops2"]
    assert client.delete(f"/api/ad-templates/{tid}").status_code == 204
    assert client.get("/api/ad-templates").json() == []


# -- Redfish client ----------------------------------------------------------------------


@pytest.fixture(params=["dell", "dell10", "hpe"])
def fake(request):
    bmc = FakeBmc(request.param)
    httpd = serve(bmc)
    yield bmc, f"127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_set_ad_groups_uses_vendor_path(fake):
    bmc, addr = fake
    c = BmcConfig(addr, "admin", "pw")
    via = c.set_ad_groups(GROUPS)
    c.close()
    if bmc.flavour == "hpe":
        assert via.startswith("AccountService")
        with pytest.raises(ConfigError):  # iLO takes at most 6
            BmcConfig(addr, "admin", "pw").set_ad_groups([{"name": f"g{i}", "role": "ReadOnly"} for i in range(7)])
        assert bmc.mappings == [{"RemoteGroup": "DC-Admins", "LocalRole": "Administrator"},
                                {"RemoteGroup": "DC-Ops", "LocalRole": "Operator"}]
    else:
        assert bmc.attributes["ADGroup.1.Name"] == "DC-Admins"
        assert bmc.attributes["ADGroup.1.Privilege"] == "511"
        assert bmc.attributes["ADGroup.2.Privilege"] == "499"
        assert bmc.attributes["ADGroup.3.Name"] == ""


def test_bad_password_is_auth_failure(fake):
    _, addr = fake
    with pytest.raises(AuthFailed):
        BmcConfig(addr, "admin", "wrong")


@pytest.mark.parametrize("net", [
    Network("10.0.0.5", "255.255.255.0", "10.0.1.1"),      # gateway outside subnet
    Network("10.0.0.0", "255.255.255.0", "10.0.0.1"),      # network address
    Network("10.0.0.255", "255.255.255.0", "10.0.0.1"),    # broadcast
    Network("10.0.0.5", "255.0.255.0", "10.0.0.1"),        # non-contiguous mask
    Network("10.0.0.5", "255.255.255.255", "10.0.0.5"),    # /32
    Network("10.0.0.5", "255.255.255.0", "10.0.0.5"),      # gateway == ip
    Network("10.0.0.5", "255.255.255.0", "10.0.0.0"),      # gateway = network address
    Network("10.0.0.5", "255.255.255.0", "10.0.0.255"),    # gateway = broadcast
    Network("10.0.0.5", "255.255.255.254", "10.0.0.4"),    # /31
    Network("10.0.0.5", "0.0.0.0", "10.0.0.4"),            # /0
    Network("nope", "255.255.255.0", "10.0.0.1"),
])
def test_invalid_networks_rejected(net):
    with pytest.raises(ValueError):
        validate_network(net)


def test_valid_network_and_with_port():
    validate_network(Network("10.0.0.5", "255.255.255.0", "10.0.0.1"))
    assert with_port("10.0.0.9", "10.0.0.5:8443") == "10.0.0.9:8443"
    assert with_port("10.0.0.9", "https://10.0.0.5") == "https://10.0.0.9"
    assert with_port("10.0.0.9", "10.0.0.5") == "10.0.0.9"


# -- jobs ------------------------------------------------------------------------------------


def test_job_applies_groups_and_ip_then_updates_server(env, fake):
    eng, client = env
    bmc, addr = fake
    add_server(eng, "S1", addr)
    port = addr.split(":")[1]
    r = client.post("/api/config-jobs", json={
        "server_serials": ["S1"], "credential": {"username": "admin", "password": "pw"},
        "ad_groups": GROUPS,
        "network": {"ip": "127.0.0.2", "netmask": "255.255.255.0", "gateway": "127.0.0.254"},
    })
    assert r.status_code == 202
    assert "pw" not in r.text
    job = wait_done(client, [r.json()["jobs"][0]["id"]])[0]
    assert job["status"] == "succeeded", job
    assert [(s["name"], s["status"]) for s in job["steps"]] == [
        ("connect", "succeeded"), ("access_groups", "succeeded"),
        ("network", "succeeded"), ("verify", "succeeded")]
    with Session(eng) as s:
        assert s.get(Server, "S1").ip == f"127.0.0.2:{port}"
        assert "pw" not in str(s.exec(select(ConfigJob)).one().model_dump())
    assert bmc.ip == "127.0.0.2"
    assert config_jobs._secrets == {}


def test_unverified_ip_change_fails_and_keeps_old_ip(env, fake):
    eng, client = env
    bmc, addr = fake
    bmc.fail_verify = True
    add_server(eng, "S1", addr)
    r = client.post("/api/config-jobs", json={
        "server_serials": ["S1"], "credential": {"username": "admin", "password": "pw"},
        "network": {"ip": "127.0.0.2", "netmask": "255.255.255.0", "gateway": "127.0.0.254"}})
    job = wait_done(client, [r.json()["jobs"][0]["id"]])[0]
    assert job["status"] == "failed" and "verify" in job["error"]
    assert job["steps"][-1]["status"] == "failed"
    with Session(eng) as s:
        assert s.get(Server, "S1").ip == addr


def test_failed_step_is_reported_and_stops_job(env, fake):
    eng, client = env
    bmc, addr = fake
    add_server(eng, "S1", addr)
    r = client.post("/api/config-jobs", json={
        "server_serials": ["S1"], "credential": {"username": "admin", "password": "WRONG"},
        "ad_groups": GROUPS})
    job = wait_done(client, [r.json()["jobs"][0]["id"]])[0]
    assert job["status"] == "failed" and job["error"].startswith("connect")
    assert [s["status"] for s in job["steps"]] == ["failed", "pending"]
    bmc.reject_patch = True
    r = client.post("/api/config-jobs", json={
        "server_serials": ["S1"], "credential": {"username": "admin", "password": "pw"},
        "ad_groups": GROUPS})
    job = wait_done(client, [r.json()["jobs"][0]["id"]])[0]
    assert job["status"] == "failed" and job["steps"][1]["status"] == "failed"


def test_stored_credential_and_template(env):
    eng, client = env
    bmc = FakeBmc("hpe")
    httpd = serve(bmc)
    try:
        add_server(eng, "S1", f"127.0.0.1:{httpd.server_address[1]}")
        cid = client.post("/api/credentials", json={"name": "c", "username": "admin", "password": "pw"}).json()["id"]
        tid = client.post("/api/ad-templates", json={"name": "t", "groups": GROUPS}).json()["id"]
        r = client.post("/api/config-jobs", json={
            "server_serials": ["S1"], "credential": {"credential_id": cid}, "ad_template_id": tid})
        assert wait_done(client, [r.json()["jobs"][0]["id"]])[0]["status"] == "succeeded"
        assert len(bmc.mappings) == 2
    finally:
        httpd.shutdown()


def test_submit_validation(env):
    eng, client = env
    add_server(eng, "S1", "127.0.0.1:1", 0)
    add_server(eng, "S2", "127.0.0.9:1", 1)
    login = {"username": "a", "password": "b"}

    def post(**kw):
        return client.post("/api/config-jobs", json={"credential": login, **kw})

    assert post(server_serials=["S1"]).status_code == 422                        # nothing to do
    assert post(server_serials=[], ad_groups=GROUPS).status_code == 422
    assert post(server_serials=["S1", "S1"], ad_groups=GROUPS).status_code == 422
    assert post(server_serials=["NOPE"], ad_groups=GROUPS).status_code == 404
    net = {"ip": "127.0.0.3", "netmask": "255.255.255.0", "gateway": "127.0.0.254"}
    assert post(server_serials=["S1", "S2"], network=net).status_code == 422     # one server only
    bad = post(server_serials=["S1"], network={**net, "gateway": "9.9.9.9"})
    assert bad.status_code == 422
    clash = post(server_serials=["S1"], network={**net, "ip": "127.0.0.9"})
    assert clash.status_code == 409
    r = client.post("/api/config-jobs", json={"server_serials": ["S1"], "credential": {"credential_id": 99},
                                              "ad_groups": GROUPS})
    assert r.status_code == 404
    assert client.get("/api/config-jobs/nope").status_code == 404


def test_same_server_cannot_have_two_active_jobs(env):
    eng, client = env
    add_server(eng, "S1", "127.0.0.1:1")
    with Session(eng) as s:
        s.add(ConfigJob(id="x", server_serial="S1", status="running", request={}, steps=[]))
        s.commit()
    r = client.post("/api/config-jobs", json={"server_serials": ["S1"],
                    "credential": {"username": "a", "password": "b"}, "ad_groups": GROUPS})
    assert r.status_code == 409


def test_restart_fails_unfinished_jobs(env):
    eng, _ = env
    with Session(eng) as s:
        s.add(ConfigJob(id="x", server_serial="S1", status="queued", request={}, steps=[]))
        s.commit()
    config_jobs.stop()
    config_jobs.start()
    with Session(eng) as s:
        job = s.get(ConfigJob, "x")
        assert job.status == "failed" and "restart" in job.error


def test_exactly_ten_workers_and_rest_queue(env, monkeypatch):
    eng, client = env
    running, peak, release = 0, 0, threading.Event()
    lock = threading.Lock()

    def fake_execute(job_id, address, login, request):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        release.wait(10)
        with lock:
            running -= 1

    monkeypatch.setattr(config_jobs, "_execute", fake_execute)
    serials = [f"S{i}" for i in range(25)]
    for i, s in enumerate(serials):
        add_server(eng, s, f"10.0.0.{i}", i)
    r = client.post("/api/config-jobs", json={"server_serials": serials,
                    "credential": {"username": "a", "password": "b"}, "ad_groups": GROUPS})
    ids = [j["id"] for j in r.json()["jobs"]]
    deadline = time.monotonic() + 5
    while running < 10 and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.3)  # give an 11th worker the chance to wrongly start
    statuses = [client.get(f"/api/config-jobs/{i}").json()["status"] for i in ids]
    assert statuses.count("running") == 10 and statuses.count("queued") == 15
    release.set()
    jobs = wait_done(client, ids)
    assert all(j["status"] == "succeeded" for j in jobs)
    assert peak == 10


# -- review fixes ----------------------------------------------------------------------------


def test_verify_network_gives_up_at_once_on_wrong_password(fake):
    _, addr = fake
    started = time.monotonic()
    with pytest.raises(AuthFailed):
        verify_network(addr, "admin", "wrong", Network("1.1.1.1", "255.255.255.0", "1.1.1.2"),
                       timeout=30, interval=0.1)
    assert time.monotonic() - started < 5


def test_secure_mode_refuses_http_and_basic_fallback(fake, monkeypatch):
    _, addr = fake
    monkeypatch.setattr(redfish_config, "INSECURE", False)
    assert secure_url("10.0.0.5:443") == "https://10.0.0.5:443"
    with pytest.raises(ConfigError, match="https"):
        secure_url("http://10.0.0.5")
    with pytest.raises(ConfigError):
        BmcConfig(f"http://{addr}", "admin", "pw")
    # the fake refuses session creation: secure login must not fall back to basic
    with pytest.raises(AuthFailed, match="basic auth"):
        redfish_api._client(f"http://{addr}", "admin", "pw", secure=True)


def test_address_helpers():
    assert host_of("https://10.0.0.5:8443") == "10.0.0.5"
    assert host_of("10.0.0.5") == "10.0.0.5"


def test_dropped_connection_on_network_patch_still_verifies(env):
    eng, client = env
    bmc = FakeBmc("hpe")
    bmc.drop_on_nic_patch = True
    httpd = serve(bmc)
    try:
        addr = f"127.0.0.1:{httpd.server_address[1]}"
        add_server(eng, "S1", addr)
        r = client.post("/api/config-jobs", json={
            "server_serials": ["S1"], "credential": {"username": "admin", "password": "pw"},
            "network": {"ip": "127.0.0.2", "netmask": "255.255.255.0", "gateway": "127.0.0.254"}})
        job = wait_done(client, [r.json()["jobs"][0]["id"]])[0]
        assert job["status"] == "succeeded", job
        with Session(eng) as s:
            assert s.get(Server, "S1").ip == addr.replace("127.0.0.1", "127.0.0.2")
    finally:
        httpd.shutdown()


def test_ilo_reset_is_issued_when_the_bmc_asks_for_it(env):
    eng, client = env
    bmc = FakeBmc("hpe")
    bmc.needs_reset = True
    httpd = serve(bmc)
    try:
        addr = f"127.0.0.1:{httpd.server_address[1]}"
        add_server(eng, "S1", addr)
        r = client.post("/api/config-jobs", json={
            "server_serials": ["S1"], "credential": {"username": "admin", "password": "pw"},
            "network": {"ip": "127.0.0.2", "netmask": "255.255.255.0", "gateway": "127.0.0.254"}})
        job = wait_done(client, [r.json()["jobs"][0]["id"]])[0]
        assert job["status"] == "succeeded", job
        assert bmc.resets == 1 and bmc.ip == "127.0.0.2"
    finally:
        httpd.shutdown()


def test_empty_ad_groups_clears_mappings(env):
    eng, client = env
    bmc = FakeBmc("hpe")
    bmc.mappings.append({"RemoteGroup": "old", "LocalRole": "ReadOnly"})
    httpd = serve(bmc)
    try:
        add_server(eng, "S1", f"127.0.0.1:{httpd.server_address[1]}")
        r = client.post("/api/config-jobs", json={
            "server_serials": ["S1"], "credential": {"username": "admin", "password": "pw"},
            "ad_groups": []})
        assert r.status_code == 202
        assert wait_done(client, [r.json()["jobs"][0]["id"]])[0]["status"] == "succeeded"
        assert bmc.mappings == []
    finally:
        httpd.shutdown()


def test_ip_check_allows_own_ip_but_not_other_servers_or_sensors(env):
    eng, client = env
    add_server(eng, "S1", "127.0.0.1:1", 0)
    add_server(eng, "S2", "127.0.0.9:1", 1)
    with Session(eng) as s:
        s.add(Sensor(sensor_id="T1", ip="127.0.0.7:2", location="top", rack=1, position=0))
        s.commit()
    login = {"username": "a", "password": "b"}
    net = {"netmask": "255.255.255.0", "gateway": "127.0.0.254"}

    def post(ip):
        return client.post("/api/config-jobs", json={
            "server_serials": ["S1"], "credential": login, "network": {"ip": ip, **net}})

    assert post("127.0.0.9").status_code == 409
    assert post("127.0.0.7").status_code == 409
    own = post("127.0.0.1")  # re-applying its own address is fine
    assert own.status_code == 202
    wait_done(client, [own.json()["jobs"][0]["id"]])


def test_concurrent_submits_for_one_server_create_one_job(env, monkeypatch):
    eng, client = env
    gate = threading.Event()
    monkeypatch.setattr(config_jobs, "_execute", lambda *a: gate.wait(10))
    add_server(eng, "S1", "127.0.0.1:1")
    codes = []

    def post():
        codes.append(client.post("/api/config-jobs", json={
            "server_serials": ["S1"], "credential": {"username": "a", "password": "b"},
            "ad_groups": GROUPS}).status_code)

    threads = [threading.Thread(target=post) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    gate.set()
    assert sorted(codes) == [202] + [409] * 7
    with Session(eng) as s:
        assert len(s.exec(select(ConfigJob)).all()) == 1
    wait_done(client, [j["id"] for j in client.get("/api/config-jobs").json()])


class TestServerSearch:
    def seed(self, eng):
        add_server(eng, "SN-A1", "10.0.0.1", 0)
        add_server(eng, "SN-B2", "10.0.1.2", 1)
        add_server(eng, "100%_x", "192.168.0.9", 2)

    def test_requires_query_and_never_lists_everything(self, env):
        eng, client = env
        self.seed(eng)
        assert client.get("/api/config/servers").status_code == 422
        assert client.get("/api/config/servers", params={"q": "   "}).status_code == 422

    def test_matches_name_ip_serial_case_insensitive(self, env):
        eng, client = env
        self.seed(eng)
        def names(q):
            items = client.get("/api/config/servers", params={"q": q}).json()["items"]
            return [s["serial_number"] for s in items]
        assert names("sn-a") == ["SN-A1"]
        assert names("10.0.1") == ["SN-B2"]
        assert names("10.0.") == ["SN-A1", "SN-B2"]
        assert names("nothing") == []

    def test_wildcards_are_literal(self, env):
        eng, client = env
        self.seed(eng)
        res = client.get("/api/config/servers", params={"q": "%_"}).json()
        assert [s["serial_number"] for s in res["items"]] == ["100%_x"]
        assert client.get("/api/config/servers", params={"q": "%"}).json()["items"][0]["serial_number"] == "100%_x"

    def test_pagination(self, env):
        eng, client = env
        self.seed(eng)
        first = client.get("/api/config/servers", params={"q": "s", "limit": 1}).json()
        assert len(first["items"]) == 1 and first["has_more"] is True
        last = client.get("/api/config/servers", params={"q": "s", "limit": 1, "offset": 1}).json()
        assert last["items"][0]["serial_number"] != first["items"][0]["serial_number"]
        assert client.get("/api/config/servers", params={"q": "s", "limit": 101}).status_code == 422

    def test_requires_login(self, env):
        main.app.dependency_overrides.pop(auth.current_user, None)
        _, client = env
        assert client.get("/api/config/servers", params={"q": "a"}).status_code in (401, 403)


def test_jobs_carry_the_server_name(env):
    eng, client = env
    add_server(eng, "S9", "10.0.0.9")
    with Session(eng) as s:
        s.add(ConfigJob(id="j1", server_serial="S9", status="queued"))
        s.add(ConfigJob(id="j2", server_serial="GONE", status="queued"))
        s.commit()
    names = {j["id"]: j["server_name"] for j in client.get("/api/config-jobs").json()}
    assert names == {"j1": "S9", "j2": "GONE"}  # falls back to the serial when the server is deleted
    assert client.get("/api/config-jobs/j1").json()["server_name"] == "S9"


@pytest.mark.parametrize("body", ["OK", "<html>done</html>"])
def test_ok_accepts_a_2xx_answer_with_a_non_json_body(body):
    class Resp:
        status = 200
        text = body

        @property
        def dict(self):
            raise JsonDecodingError("not json")

    assert redfish_config._ok(Resp(), "/x") == {}
