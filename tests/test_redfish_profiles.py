"""The client against mock BMCs that imitate iDRAC 9/10 and iLO 5/6."""

import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "mockup_servers"))
import redfish_mockup as rm

import redfish_api
from faults import classify


def start(profile: str):
    mock = rm.MockServer(0, "127.0.0.1", 0, 0.0, 1, 1, ("admin", "password"), True,
                         profile=profile)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), rm.make_handler(mock))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return mock, httpd, f"127.0.0.1:{httpd.server_address[1]}"


@pytest.fixture(params=["generic", "idrac9", "idrac10", "ilo5", "ilo6"])
def bmc(request):
    redfish_api._layouts.clear()
    mock, httpd, addr = start(request.param)
    for s in mock.sensors:
        s.fail_chance = 0.0
    yield request.param, mock, addr
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.parametrize("auth", ["session", "basic"])
def test_snapshot_every_profile(bmc, monkeypatch, auth):
    profile, mock, addr = bmc
    monkeypatch.setattr(redfish_api, "BMC_AUTH", auth)
    snap = redfish_api.get_server_snapshot(addr, retries=1)

    assert snap["health"] in ("OK", "Warning", "Critical")
    layout = redfish_api._layouts[addr]
    assert layout.system.endswith("/" + mock.system_id)
    assert snap["vendor"] == {"generic": "generic", "idrac9": "dell", "idrac10": "dell",
                              "ilo5": "hpe", "ilo6": "hpe"}[profile]
    assert len(snap["thermal"]["Fans"]) == mock.fan_count
    assert len(snap["power"]["PowerSupplies"]) == mock.psu_count
    assert snap["thermal"]["Redundancy"] and snap["power"]["Redundancy"]
    intake = [t for t in snap["thermal"]["Temperatures"] if t.get("PhysicalContext") == "Intake"]
    assert len(intake) == 1 and intake[0]["ReadingCelsius"] is not None
    assert not classify(snap["thermal"], snap["power"]).faults


def test_layout_follows_profile_schema(bmc):
    _, mock, addr = bmc
    redfish_api.get_server_snapshot(addr, retries=1)
    layout = redfish_api._layouts[addr]
    assert (layout.thermal is not None) == mock.legacy
    assert (layout.thermal_subsystem is not None) == mock.subsystem


def test_canonical_ids_do_not_exist_on_idrac():
    _, httpd, addr = start("idrac9")
    try:
        import httpx
        r = httpx.get(f"http://{addr}/redfish/v1/Systems/1", auth=("admin", "password"))
        assert r.status_code == 404
        r = httpx.get(f"http://{addr}/redfish/v1/Systems/System.Embedded.1",
                      auth=("admin", "password"))
        assert r.status_code == 200
    finally:
        httpd.shutdown()


def test_dead_psu_and_failed_fan_detected(bmc):
    _, mock, addr = bmc
    if mock.psu_count > 1:
        mock.dead_psus = {1}
    fan = mock.of_kind("fan")[0]
    fan.base = fan.off_base = 0
    fan.current = 0
    fan.noise = 0
    fan.range = (0, 0)
    snap = redfish_api.get_server_snapshot(addr, retries=1)
    faults = classify(snap["thermal"], snap["power"]).faults
    assert any(k.startswith("fan:") for k in faults)
    if mock.psu_count > 1:
        assert any(k.startswith("psu:") for k in faults)
        assert any(k.startswith("redundancy:") for k in faults)


def test_wrong_password(bmc):
    from errors import AuthFailed
    _, _, addr = bmc
    old = redfish_api.BMC_PASSWORD
    redfish_api.BMC_PASSWORD = "nope"
    try:
        with pytest.raises(AuthFailed):
            redfish_api.get_server_snapshot(addr, retries=1)
    finally:
        redfish_api.BMC_PASSWORD = old


def test_base_url(monkeypatch):
    assert redfish_api.base_url("10.0.0.5") == "http://10.0.0.5"
    assert redfish_api.base_url("https://10.0.0.5/") == "https://10.0.0.5"
    monkeypatch.setattr(redfish_api, "BMC_SCHEME", "https")
    assert redfish_api.base_url("10.0.0.5:8443") == "https://10.0.0.5:8443"


def test_normalizers():
    fan = redfish_api.normalize_fan(
        {"Name": "Fan 1", "SpeedPercent": {"Reading": 40, "SpeedRPM": 5000}, "Status": {}})
    assert fan["Reading"] == 5000 and fan["ReadingUnits"] == "RPM"
    pct = redfish_api.normalize_fan({"Name": "F", "SpeedPercent": {"Reading": 40}})
    assert pct["Reading"] == 40 and pct["ReadingUnits"] == "Percent"
    temps = redfish_api.normalize_temperatures({"TemperatureReadingsCelsius": [
        {"DeviceName": "System Board Inlet Temp", "Reading": 22},
        {"DeviceName": "CPU1", "Reading": None}]})
    assert temps[0]["PhysicalContext"] == "Intake"
    assert temps[1]["Status"]["State"] == "UnavailableOffline"
    red = redfish_api.normalize_redundancy([{"Status": {"Health": "OK"}}] * 2, "PSU Redundancy")
    assert [r["Name"] for r in red] == ["PSU Redundancy", "PSU Redundancy 2"]


def test_absent_fan_and_critical_percent_fan():
    thermal = {"Fans": [
        {"Name": "empty", "Reading": 0, "Status": {"State": "Absent"}},
        {"Name": "dead", "Reading": 12, "ReadingUnits": "Percent",
         "Status": {"State": "Enabled", "Health": "Critical"}},
    ]}
    faults = classify(thermal, {}).faults
    assert list(faults) == ["fan:dead"] and "Percent" in faults["fan:dead"]
