"""The writable iDRAC / iLO surface of the mock BMCs: accounts, directory
group mappings and manager network settings."""

import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "mockup_servers"))
import redfish_mockup as rm

AUTH = ("admin", "password")
GOOD_PW = "Correct-Horse-9"


def start(profile):
    mock = rm.MockServer(3, "127.0.0.1", 0, 0.0, 1, 1, AUTH, True, profile=profile)
    mock.error_rate = 0.0
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), rm.make_handler(mock))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return mock, httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


@pytest.fixture(params=["idrac9", "idrac10", "ilo5", "ilo6"])
def bmc(request):
    mock, httpd, base = start(request.param)
    with httpx.Client(base_url=base, auth=AUTH) as client:
        yield request.param, mock, client
    httpd.shutdown()
    httpd.server_close()


def paths(mock):
    c = mock.config
    mid = mock.manager_id
    return {
        "eth": f"/redfish/v1/Managers/{mid}/EthernetInterfaces/{c.eth_id}",
        "accounts": c.acct_base.replace("/Managers/1", "/Managers/" + mid),
    }


def ids(resp):
    return [m["Message"] for m in resp.json()["error"]["@Message.ExtendedInfo"]]


def test_vendor_accurate_paths_and_id_rewrite(bmc):
    profile, mock, c = bmc
    p = paths(mock)
    root = c.get("/redfish/v1").json()
    assert root["AccountService"]["@odata.id"] == "/redfish/v1/AccountService"
    svc = c.get("/redfish/v1/AccountService").json()
    if profile.startswith("idrac"):
        assert p["accounts"] == "/redfish/v1/Managers/iDRAC.Embedded.1/Accounts"
        assert svc["Accounts"]["@odata.id"] == p["accounts"]
        assert len(c.get(p["accounts"]).json()["Members"]) == 16
    else:
        assert p["accounts"] == "/redfish/v1/AccountService/Accounts"
    # the canonical id must not leak on renamed profiles
    assert c.get("/redfish/v1/Managers/1/EthernetInterfaces").status_code == (
        404 if profile.startswith("idrac") else 200)
    assert c.get(p["eth"]).json()["IPv4Addresses"][0]["Address"].startswith("10.20.")


def test_generic_profile_has_no_config_surface():
    mock, httpd, base = start("generic")
    try:
        with httpx.Client(base_url=base, auth=AUTH) as c:
            assert c.get("/redfish/v1/AccountService").status_code == 404
            assert c.patch("/redfish/v1/Managers/1", json={}).status_code == 405
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_network_patch_is_validated_and_atomic(bmc):
    profile, mock, c = bmc
    eth = paths(mock)["eth"]
    before = c.get(eth).json()
    bad = c.patch(eth, json={"IPv4StaticAddresses": [
        {"Address": "10.9.0.5", "SubnetMask": "255.0.255.0", "Gateway": "10.9.0.1"}]})
    assert bad.status_code == 400
    assert c.get(eth).json() == before          # nothing applied
    if profile == "idrac9":
        # iDRAC9 only takes network changes through Attributes
        assert c.patch(eth, json={"DHCPv4": {"DHCPEnabled": False}}).status_code == 400
        attrs = "/redfish/v1/Managers/iDRAC.Embedded.1/Attributes"
        ok = c.patch(attrs, json={"Attributes": {"IPv4.1.Address": "10.9.0.5", "IPv4.1.Netmask": "255.255.255.0",
                                                   "IPv4.1.Gateway": "10.9.0.1"}})
    else:
        ok = c.patch(eth, json={"IPv4StaticAddresses": [
            {"Address": "10.9.0.5", "SubnetMask": "255.255.255.0", "Gateway": "10.9.0.1"}]})
    assert ok.status_code == 200
    addr = c.get(eth).json()["IPv4Addresses"][0]
    assert (addr["Address"], addr["SubnetMask"], addr["Gateway"]) == ("10.9.0.5", "255.255.255.0", "10.9.0.1")
    # gateway outside the subnet is a conflict
    out = c.patch(eth if profile != "idrac9" else attrs,
                  json={"IPv4StaticAddresses": [{"Gateway": "192.168.1.1"}]} if profile != "idrac9"
                  else {"Attributes": {"IPv4.1.Gateway": "192.168.1.1"}})
    assert out.status_code == 400


def test_dell_static_ip_rejected_while_dhcp_enabled():
    mock, httpd, base = start("idrac9")
    try:
        with httpx.Client(base_url=base, auth=AUTH) as c:
            attrs = "/redfish/v1/Managers/iDRAC.Embedded.1/Attributes"
            assert c.patch(attrs, json={"Attributes": {"IPv4.1.DHCPEnable": "Enabled"}}).status_code == 200
            r = c.patch(attrs, json={"Attributes": {"IPv4.1.Address": "10.9.0.5"}})
            assert r.status_code == 400 and "The feature DHCP is enabled." in ids(r)
            # disabling DHCP and setting the address together is accepted here
            both = {"IPv4.1.DHCPEnable": "Disabled", "IPv4.1.Address": "10.20.0.9"}
            assert c.patch(attrs, json={"Attributes": both}).status_code == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_directory_group_mapping_roundtrip(bmc):
    profile, mock, c = bmc
    mapping = [{"RemoteGroup": "dc-admins", "LocalRole": "Administrator"},
               {"RemoteGroup": "dc-ops", "LocalRole": "Operator"}]
    if profile == "idrac9":
        attrs = "/redfish/v1/Managers/iDRAC.Embedded.1/Attributes"
        # standard AccountService is read-only on iDRAC9
        assert c.patch("/redfish/v1/AccountService",
                       json={"ActiveDirectory": {"RemoteRoleMapping": mapping}}).status_code == 400
        r = c.patch(attrs, json={"Attributes": {
            "ActiveDirectory.1.DomainController1": "dc1.corp.local", "ActiveDirectory.1.Enable": "Enabled",
            "ADGroup.1.Name": "dc-admins", "ADGroup.1.Privilege": "511",
            "ADGroup.2.Name": "dc-ops", "ADGroup.2.Privilege": "499"}})
    else:
        r = c.patch("/redfish/v1/AccountService", json={"ActiveDirectory": {
            "ServiceEnabled": True, "ServiceAddresses": ["dc1.corp.local"], "RemoteRoleMapping": mapping}})
    assert r.status_code == 200, r.text
    ad = c.get("/redfish/v1/AccountService").json()["ActiveDirectory"]
    assert ad["ServiceEnabled"] and ad["ServiceAddresses"] == ["dc1.corp.local"]
    assert ad["RemoteRoleMapping"] == mapping
    assert ad["Authentication"]["Password"] is None
    # enabling without a controller, a bad role, and an over-long list are all refused
    if profile != "idrac9":
        assert c.patch("/redfish/v1/AccountService",
                       json={"ActiveDirectory": {"RemoteRoleMapping": [{"RemoteGroup": "x", "LocalRole": "God"}]}}
                       ).status_code == 400
        too_many = [{"RemoteGroup": f"g{i}", "LocalRole": "ReadOnly"} for i in range(7)]
        assert c.patch("/redfish/v1/AccountService",
                       json={"ActiveDirectory": {"RemoteRoleMapping": too_many}}).status_code == 400
        assert c.get("/redfish/v1/AccountService").json()["ActiveDirectory"]["RemoteRoleMapping"] == mapping


def test_account_lifecycle_and_privileges(bmc):
    profile, mock, c = bmc
    base = paths(mock)["accounts"]
    if profile.startswith("ilo"):
        r = c.post(base, json={"UserName": "bob", "Password": GOOD_PW, "RoleId": "Operator"})
        assert r.status_code == 201
        acct = r.headers["Location"]
        assert c.post(base, json={"UserName": "bob", "Password": GOOD_PW}).status_code == 400   # duplicate
        assert c.post(base, json={"UserName": "weak", "Password": "short"}).status_code == 400
    else:
        assert c.post(base, json={"UserName": "bob", "Password": GOOD_PW}).status_code == 405
        acct = base + "/3"
        assert c.patch(acct, json={"UserName": "bob", "Password": GOOD_PW, "RoleId": "Operator",
                                   "Enabled": True}).status_code == 200
    body = c.get(acct).json()
    assert body["UserName"] == "bob"
    assert body["RoleId"] == "Operator"
    assert "Password" not in str(body.get("Password", ""))
    # an Operator can read but not configure
    with httpx.Client(base_url=c.base_url, auth=("bob", GOOD_PW)) as bob:
        assert bob.get(acct).status_code == 200
        assert bob.patch(acct, json={"RoleId": "Administrator"}).status_code == 403
    # password change takes effect for logins; the old one stops working
    assert c.patch(acct, json={"Password": "Another-Pass-1"}).status_code == 200
    def login(pw):
        return httpx.post(str(c.base_url) + "/redfish/v1/SessionService/Sessions",
                          json={"UserName": "bob", "Password": pw}).status_code
    assert login(GOOD_PW) == 401 and login("Another-Pass-1") == 201


def test_cannot_remove_last_administrator(bmc):
    profile, mock, c = bmc
    base = paths(mock)["accounts"]
    admin = base + ("/2" if profile.startswith("idrac") else "/1")
    assert c.patch(admin, json={"RoleId": "ReadOnly"}).status_code == 400
    if profile.startswith("ilo"):
        assert c.delete(admin).status_code == 400
        c.post(base, json={"UserName": "tmp", "Password": GOOD_PW})
        assert c.delete(base + "/2").status_code == 200
        assert c.get(base + "/2").status_code == 404


def test_etag_if_match(bmc):
    profile, mock, c = bmc
    eth = paths(mock)["eth"]
    first = c.get(eth)
    etag = first.headers["ETag"]
    assert etag.startswith("W/") == profile.startswith("ilo")
    payload = {"StaticNameServers": ["10.20.0.9"]} if profile != "idrac9" else None
    if payload is None:
        eth = paths(mock)["accounts"] + "/3"
        etag = c.get(eth).headers["ETag"]
        payload = {"UserName": "carol"}
    assert c.patch(eth, json=payload, headers={"If-Match": '"stale"'}).status_code == 412
    ok = c.patch(eth, json=payload, headers={"If-Match": etag})
    assert ok.status_code == 200 and ok.headers["ETag"] != etag
    assert c.patch(eth, json=payload, headers={"If-Match": etag}).status_code == 412   # now stale


def test_unknown_and_readonly_properties_rejected(bmc):
    profile, mock, c = bmc
    r = c.patch(paths(mock)["eth"], json={"MACAddress": "00:00:00:00:00:01"})
    assert r.status_code == 400
    assert c.patch(paths(mock)["eth"], content=b"{nope").status_code == 400


# -- regressions and guards found in review ---------------------------------

def admin_path(profile, mock):
    return paths(mock)["accounts"] + ("/2" if profile.startswith("idrac") else "/1")


def add_user(profile, mock, c, name="bob", role="Operator"):
    base = paths(mock)["accounts"]
    if profile.startswith("ilo"):
        r = c.post(base, json={"UserName": name, "Password": GOOD_PW, "RoleId": role})
        assert r.status_code == 201
        return r.headers["Location"]
    slot = base + "/3"
    assert c.patch(slot, json={"UserName": name, "Password": GOOD_PW, "RoleId": role,
                               "Enabled": True}).status_code == 200
    return slot


@pytest.fixture(params=["ilo5", "ilo6"])
def ilo(request):
    mock, httpd, base = start(request.param)
    with httpx.Client(base_url=base, auth=AUTH) as client:
        yield mock, client
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(params=["idrac9", "idrac10"])
def idrac(request):
    mock, httpd, base = start(request.param)
    with httpx.Client(base_url=base, auth=AUTH) as client:
        yield mock, client
    httpd.shutdown()
    httpd.server_close()


def test_hpe_directory_port_is_kept(ilo):
    mock, c = ilo
    r = c.patch("/redfish/v1/AccountService", json={"ActiveDirectory": {
        "ServiceEnabled": True, "ServiceAddresses": ["ad.example:3269"]}})
    assert r.status_code == 200
    svc = c.get("/redfish/v1/AccountService").json()
    assert svc["Oem"]["Hpe"]["DirectorySettings"]["LdapServerPort"] == 3269
    # a rejected request must not move the port (atomic)
    bad = c.patch("/redfish/v1/AccountService", json={"ActiveDirectory": {
        "ServiceAddresses": ["other:4000"], "RemoteRoleMapping": [{"RemoteGroup": "x", "LocalRole": "God"}]}})
    assert bad.status_code == 400
    assert c.get("/redfish/v1/AccountService").json()["Oem"]["Hpe"]["DirectorySettings"]["LdapServerPort"] == 3269
    assert c.patch("/redfish/v1/AccountService", json={"ActiveDirectory": {
        "ServiceAddresses": ["ad.example:99999"]}}).status_code == 400


def test_hpe_cannot_lock_out_local_accounts(ilo):
    mock, c = ilo
    r = c.patch("/redfish/v1/AccountService", json={
        "LocalAccountAuth": "Disabled",
        "ActiveDirectory": {"ServiceEnabled": True, "ServiceAddresses": ["ad.example"]}})
    assert r.status_code == 400
    assert c.get("/redfish/v1/AccountService").status_code == 200   # root still logs in
    assert c.get("/redfish/v1/AccountService").json()["ActiveDirectory"]["ServiceEnabled"] is False
    # enabling a directory without a server is refused
    assert c.patch("/redfish/v1/AccountService",
                   json={"ActiveDirectory": {"ServiceEnabled": True}}).status_code == 400


def test_hpe_ad_and_ldap_are_exclusive(ilo):
    mock, c = ilo
    assert c.patch("/redfish/v1/AccountService", json={"ActiveDirectory": {
        "ServiceEnabled": True, "ServiceAddresses": ["a"]}}).status_code == 200
    r = c.patch("/redfish/v1/AccountService", json={"LDAP": {"ServiceEnabled": True, "ServiceAddresses": ["b"]}})
    assert r.status_code == 400
    assert c.patch("/redfish/v1/AccountService", json={
        "ActiveDirectory": {"ServiceEnabled": False}, "LDAP": {"ServiceEnabled": True,
                                                                "ServiceAddresses": ["b"]}}).status_code == 200


def test_hpe_account_cap_and_duplicates(ilo):
    mock, c = ilo
    base = paths(mock)["accounts"]
    for i in range(11):                      # root + 11 = 12
        assert c.post(base, json={"UserName": f"u{i}", "Password": GOOD_PW}).status_code == 201
    over = c.post(base, json={"UserName": "one-too-many", "Password": GOOD_PW})
    assert over.status_code == 400 and "No more resources" in ids(over)[0]
    # renaming onto an existing name is refused too
    assert c.patch(base + "/2", json={"UserName": "u1"}).status_code == 400
    assert c.patch(base + "/2", json={"UserName": "admin"}).status_code == 400


def test_dell_slot_one_error_names_the_property(idrac):
    mock, c = idrac
    slot = paths(mock)["accounts"] + "/1"
    r = c.patch(slot, json={"Password": GOOD_PW})
    assert r.status_code == 400 and "Password" in ids(r)[0] and "UserName" not in ids(r)[0]
    assert c.patch(slot, json={"UserName": "anon"}).status_code == 400


def test_disabling_or_locking_the_only_admin_is_refused(idrac):
    mock, c = idrac
    admin = admin_path(mock.profile_name, mock)
    assert c.patch(admin, json={"Enabled": False}).status_code == 400
    assert c.patch(admin, json={"UserName": ""}).status_code == 400
    assert c.get(admin).json()["UserName"] == "admin"


def test_locked_account_cannot_log_in(bmc):
    profile, mock, c = bmc
    if profile.startswith("ilo"):
        pytest.skip("iLO accounts have no Locked property in this mock")
    acct = add_user(profile, mock, c)
    assert c.patch(acct, json={"Locked": True}).status_code == 200
    r = httpx.post(str(c.base_url) + "/redfish/v1/SessionService/Sessions",
                   json={"UserName": "bob", "Password": GOOD_PW})
    assert r.status_code == 401


def test_if_match_star_is_accepted(bmc):
    profile, mock, c = bmc
    eth = paths(mock)["eth"]
    body = {"StaticNameServers": ["10.20.0.9"]} if profile != "idrac9" else None
    target = eth if body else paths(mock)["accounts"] + "/3"
    r = c.patch(target, json=body or {"UserName": "dora"}, headers={"If-Match": "*"})
    assert r.status_code == 200


def test_gateway_and_address_edge_cases(bmc):
    profile, mock, c = bmc
    eth = paths(mock)["eth"]

    def patch(address, mask, gw):
        if profile == "idrac9":
            attrs = "/redfish/v1/Managers/iDRAC.Embedded.1/Attributes"
            return c.patch(attrs, json={"Attributes": {"IPv4.1.Address": address, "IPv4.1.Netmask": mask,
                                                         "IPv4.1.Gateway": gw}}).status_code
        return c.patch(eth, json={"IPv4StaticAddresses": [
            {"Address": address, "SubnetMask": mask, "Gateway": gw}]}).status_code

    assert patch("10.9.0.0", "255.255.255.0", "10.9.0.1") == 400      # network address
    assert patch("10.9.0.255", "255.255.255.0", "10.9.0.1") == 400    # broadcast address
    assert patch("10.9.0.5", "255.255.255.0", "10.9.0.0") == 400      # gateway = network
    assert patch("10.9.0.5", "255.255.255.0", "10.9.0.255") == 400    # gateway = broadcast
    assert patch("10.9.0.5", "255.255.255.0", "10.9.0.5") == 400      # gateway = host
    assert patch("10.9.0.5", "0.0.0.0", "10.9.0.1") == 400            # empty mask
    assert patch("10.9.0.5", "255.255.255.0", "10.9.0.1") == 200


def test_sessions_end_when_the_account_changes(bmc):
    profile, mock, c = bmc
    acct = add_user(profile, mock, c)
    root = str(c.base_url)

    def login():
        r = httpx.post(root + "/redfish/v1/SessionService/Sessions",
                       json={"UserName": "bob", "Password": GOOD_PW})
        assert r.status_code == 201
        return {"X-Auth-Token": r.headers["X-Auth-Token"]}

    def alive(tok):
        return httpx.get(root + "/redfish/v1/AccountService", headers=tok).status_code == 200

    tok = login()
    assert alive(tok)
    assert c.patch(acct, json={"Password": "Brand-New-Pass-2"}).status_code == 200
    assert not alive(tok)                       # re-password ends the session
    GOOD = "Brand-New-Pass-2"
    r = httpx.post(root + "/redfish/v1/SessionService/Sessions", json={"UserName": "bob", "Password": GOOD})
    tok = {"X-Auth-Token": r.headers["X-Auth-Token"]}
    assert alive(tok)
    if profile.startswith("ilo"):
        assert c.delete(acct).status_code == 200
    else:
        assert c.patch(acct, json={"Enabled": False}).status_code == 200
    assert not alive(tok)
    # the admin's own sessions are untouched by other accounts' changes
    assert c.get("/redfish/v1/AccountService").status_code == 200
