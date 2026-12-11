"""Writable, vendor-flavoured BMC configuration for the Redfish mockup.

Adds, for the iDRAC 9/10 and iLO 5/6 profiles only:

* local accounts and roles          (GET / PATCH, plus POST / DELETE on iLO)
* directory (AD / LDAP) group maps  (Dell: ``Attributes`` + AccountService on
                                     iDRAC10; HPE: AccountService PATCH)
* manager network configuration     (EthernetInterfaces and, on Dell,
                                     ``Attributes`` IPv4.1.*)

Everything is canonical-id based (``/redfish/v1/Managers/1/...``); the HTTP
layer in redfish_mockup.py maps ids to the profile (``iDRAC.Embedded.1``).
State lives in memory, per server, and is mutated under the server's lock.

This is a simulation built from public vendor documentation and community
reports, not a firmware clone; see mockup_servers/README.md for the paths and
the deliberate simplifications.
"""

import copy
import hashlib
import hmac
import ipaddress
import json
import re

# ---------------------------------------------------------------------------
# Messages / errors
# ---------------------------------------------------------------------------

BASE = "Base.1.16."
MESSAGES = {
    "Success": ("OK", "The request completed successfully."),
    "PropertyUnknown": ("Warning", "The property %s is not in the list of valid properties for the resource."),
    "PropertyNotWritable": ("Warning", "The property %s is a read only property and cannot be assigned a value."),
    "PropertyValueNotInList": ("Warning", "The value %s for the property %s is not in the list of acceptable values."),
    "PropertyValueFormatError": ("Warning", "The value %s for the property %s is of a different format than the property can accept."),
    "PropertyValueTypeError": ("Warning", "The value %s for the property %s is of a different type than the property can accept."),
    "PropertyValueConflict": ("Warning", "The property %s could not be written because its value would conflict with the value of the property %s."),
    "PropertyMissing": ("Warning", "The property %s is a required property and must be included in the request."),
    "ResourceAlreadyExists": ("Critical", "The requested resource already exists."),
    "CreateLimitReachedForResource": ("Critical", "No more resources can be created."),
    "ResourceNotFound": ("Critical", "The requested resource of type %s named %s was not found."),
    "InsufficientPrivilege": ("Critical", "There are insufficient privileges for the account or credentials associated with the current session to perform the requested operation."),
    "PreconditionFailed": ("Critical", "The ETag supplied did not match the ETag required to change this resource."),
    "ActionNotSupported": ("Critical", "The action %s is not supported by the resource."),
    "MalformedJSON": ("Critical", "The request body submitted was malformed JSON and could not be parsed by the receiving service."),
    # Seen in the wild when a static address is sent to an iDRAC with DHCP on.
    "IDRAC.2.8.ISM0013": ("Informational", "The feature DHCP is enabled."),
}


def ext(msg_id, args=(), related=None):
    sev, template = MESSAGES[msg_id]
    text = template % tuple(args) if args else template
    out = {
        "@odata.type": "#Message.v1_1_1.Message",
        "MessageId": msg_id if "." in msg_id else BASE + msg_id,
        "Message": text,
        "Severity": sev,
        "MessageArgs": [str(a) for a in args],
        "Resolution": "Correct the request and resubmit it.",
    }
    if related:
        out["RelatedProperties"] = related
    return out


class RfError(Exception):
    def __init__(self, status, *messages):
        super().__init__(status)
        self.status = status
        self.messages = [m if isinstance(m, dict) else ext(*m) for m in messages]


def fail(status, msg_id, args=(), related=None):
    return RfError(status, ext(msg_id, args, related))


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ROLES = ("Administrator", "Operator", "ReadOnly")
STD_PRIVS = {
    "Administrator": ["Login", "ConfigureManager", "ConfigureUsers", "ConfigureSelf", "ConfigureComponents"],
    "Operator": ["Login", "ConfigureSelf", "ConfigureComponents"],
    "ReadOnly": ["Login", "ConfigureSelf"],
}
HPE_PRIVS = ("LoginPriv", "RemoteConsolePriv", "VirtualPowerAndResetPriv", "VirtualMediaPriv",
             "HostBIOSConfigPriv", "iLOConfigPriv", "UserConfigPriv", "HostNICConfigPriv",
             "HostStorageConfigPriv", "SystemRecoveryConfigPriv")
HPE_ROLE_PRIVS = {
    "Administrator": set(HPE_PRIVS),
    "Operator": {"LoginPriv", "RemoteConsolePriv", "VirtualPowerAndResetPriv", "VirtualMediaPriv"},
    "ReadOnly": {"LoginPriv"},
}
# Dell AD group privilege bitmasks (iDRAC role defaults).
DELL_PRIV = {"Administrator": "511", "Operator": "499", "ReadOnly": "1", "None": "0"}
DELL_PRIV_REV = {v: k for k, v in DELL_PRIV.items()}

DELL_USER_SLOTS = 16
DELL_USER_RE = re.compile(r"[A-Za-z0-9_.@-]{1,16}")
DELL_PW = (4, 40)
HPE_MAX_ACCOUNTS = 12
HPE_USER_MAX = 39
HPE_PW = (8, 39)
DELL_AD_GROUPS = 5
HPE_AD_GROUPS = 6


def _hpe_privs(role):
    return {p: p in HPE_ROLE_PRIVS[role] for p in HPE_PRIVS}


def _etag(vendor, body):
    digest = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return '"%s"' % digest[:16] if vendor == "dell" else 'W/"%s"' % digest[:16].upper()


def _ipv4(value, prop, allow_empty=False):
    if allow_empty and value in ("", None):
        return ""
    try:
        if not isinstance(value, str):
            raise ValueError
        return str(ipaddress.IPv4Address(value))
    except ValueError:
        raise fail(400, "PropertyValueFormatError", (value, prop), ["#" + prop.replace(".", "/")])


def _mask(value, prop):
    value = _ipv4(value, prop)
    bits = bin(int(ipaddress.IPv4Address(value)))[2:].zfill(32)
    if "01" in bits or value == "0.0.0.0":
        raise fail(400, "PropertyValueFormatError", (value, prop))
    return value


def _check_subnet(address, mask, gateway):
    if not (address and mask and gateway):
        return
    net = ipaddress.IPv4Network("%s/%s" % (address, mask), strict=False)
    unusable = (net.network_address, net.broadcast_address)
    gw, ad = ipaddress.IPv4Address(gateway), ipaddress.IPv4Address(address)
    if gw not in net or ad in unusable:
        raise fail(400, "PropertyValueConflict", ("Gateway", "Address"))
    if gw in unusable or gw == ad:
        raise fail(400, "PropertyValueConflict", ("Gateway", "Address"))


# ---------------------------------------------------------------------------
# State + dispatcher
# ---------------------------------------------------------------------------

class BmcConfig:
    """One per MockServer whose profile is an iDRAC or iLO."""

    def __init__(self, profile_name, index, admin):
        self.vendor = "dell" if profile_name.startswith("idrac") else "hpe"
        self.gen = int(re.sub(r"\D", "", profile_name))
        user, pw = admin or ("root", "calvin")
        self.eth_id = "NIC.1" if self.vendor == "dell" else "1"
        self.mgr = "/redfish/v1/Managers/1"
        self.acct_base = (self.mgr + "/Accounts") if self.vendor == "dell" else "/redfish/v1/AccountService/Accounts"
        self.role_base = (self.mgr + "/Roles") if self.vendor == "dell" else "/redfish/v1/AccountService/Roles"
        self.eth_base = self.mgr + "/EthernetInterfaces"
        self.attr_path = self.mgr + "/Attributes"

        self.accounts = {}
        if self.vendor == "dell":
            for n in range(1, DELL_USER_SLOTS + 1):
                self.accounts[str(n)] = {"UserName": "", "Password": "", "RoleId": "None",
                                         "Enabled": False, "Locked": False}
            self.accounts["2"].update(UserName=user, Password=pw, RoleId="Administrator", Enabled=True)
        else:
            self.accounts["1"] = self._hpe_account(user, pw, "Administrator")
            self.next_id = 2
        self.revoked = set()   # user names whose sessions must end (see take_revoked)

        n = index
        base = "10.20.%d" % (n // 200)
        host = 10 + n % 200
        self.net = {
            "dhcp": False,
            "lease": {"address": "%s.%d" % (base, 210 + n % 40), "netmask": "255.255.255.0",
                      "gateway": base + ".1"},
            "static": {"address": "%s.%d" % (base, host), "netmask": "255.255.255.0",
                       "gateway": base + ".1"},
            "dns": [base + ".2", base + ".3"],
            "mac": "AC:1F:6B:%02X:%02X:%02X" % (n // 256 % 256, n % 256, 0x40 + n % 64),
        }
        self.attrs = {}      # Dell non-network attributes
        self.hpe_dir = {}    # HPE directory state
        if self.vendor == "dell":
            self._dell_attr_defaults()
        else:
            self._hpe_dir_defaults()

    # -- helpers ------------------------------------------------------------

    def _hpe_account(self, user, pw, role):
        return {"UserName": user, "Password": pw, "LoginName": user,
                "Privileges": _hpe_privs(role)}

    def _hpe_role(self, acct):
        on = {p for p, v in acct["Privileges"].items() if v}
        if on >= HPE_ROLE_PRIVS["Administrator"]:
            return "Administrator"
        if "UserConfigPriv" not in on and "iLOConfigPriv" not in on and on >= HPE_ROLE_PRIVS["Operator"]:
            return "Operator"
        return "ReadOnly"

    def role_of(self, acct):
        return acct["RoleId"] if self.vendor == "dell" else self._hpe_role(acct)

    def _dell_attr_defaults(self):
        a = self.attrs
        a.update({"ActiveDirectory.1.Enable": "Disabled", "ActiveDirectory.1.Schema": "Extended Schema",
                  "ActiveDirectory.1.CertValidationEnable": "Enabled", "ActiveDirectory.1.AuthTimeout": 120,
                  "ActiveDirectory.1.RacName": "", "ActiveDirectory.1.RacDomain": "",
                  "UserDomain.1.Name": ""})
        for i in (1, 2, 3):
            a["ActiveDirectory.1.DomainController%d" % i] = ""
            a["ActiveDirectory.1.GlobalCatalog%d" % i] = ""
        for i in range(1, DELL_AD_GROUPS + 1):
            a.update({"ADGroup.%d.Name" % i: "", "ADGroup.%d.Domain" % i: "", "ADGroup.%d.Privilege" % i: "0"})

    def _hpe_dir_defaults(self):
        blank = {"ServiceEnabled": False, "ServiceAddresses": [], "Username": "", "Password": "",
                 "RemoteRoleMapping": []}
        self.hpe_dir = {"ActiveDirectory": copy.deepcopy(blank), "LDAP": copy.deepcopy(blank),
                        "LdapServerPort": 636}
        self.hpe_dir["LDAP"].update(BaseDistinguishedNames=[], UsernameAttribute="uid", GroupsAttribute="memberOf")

    def verify(self, user, password):
        """Return the account dict if the credentials are valid, else None."""
        for acct in self.accounts.values():
            if acct["UserName"] and acct["UserName"] == user and acct.get("Enabled", True) \
                    and not acct.get("Locked") \
                    and hmac.compare_digest(str(acct["Password"]), str(password)):
                return acct
        return None

    def _find(self, user):
        for acct in self.accounts.values():
            if acct["UserName"] and acct["UserName"] == user:
                return acct

    def _can(self, actor, what):
        if actor is None:       # server runs without --auth
            return True
        acct = self._find(actor)
        if not acct:
            return False
        if self.vendor == "dell":
            return acct["RoleId"] == "Administrator"
        return acct["Privileges"]["UserConfigPriv" if what == "users" else "iLOConfigPriv"]

    # -- effective network ---------------------------------------------------

    def _eff(self):
        n = self.net
        return n["lease"] if n["dhcp"] else n["static"]

    # -- rendering ------------------------------------------------------------

    def _odata(self, path, type_, id_, name, **extra):
        return {"@odata.id": path, "@odata.type": type_, "Id": id_, "Name": name, **extra}

    def render(self, path):
        """Resource body for path, or None when this module doesn't own it."""
        v = self.vendor
        if path == "/redfish/v1/AccountService":
            return self._account_service()
        if path == self.acct_base:
            ids = [i for i, a in self.accounts.items() if v == "dell" or a["UserName"]]
            return self._coll(path, "#ManagerAccountCollection.ManagerAccountCollection", "Accounts", ids)
        if path == self.role_base:
            return self._coll(path, "#RoleCollection.RoleCollection", "Roles", ROLES)
        m = re.fullmatch(re.escape(self.role_base) + r"/([^/]+)", path)
        if m and m.group(1) in ROLES:
            r = m.group(1)
            return self._odata(path, "#Role.v1_3_1.Role", r, r, RoleId=r, IsPredefined=True,
                               AssignedPrivileges=STD_PRIVS[r],
                               **({"OemPrivileges": sorted(HPE_ROLE_PRIVS[r])} if v == "hpe" else {}))
        m = re.fullmatch(re.escape(self.acct_base) + r"/([^/]+)", path)
        if m and m.group(1) in self.accounts:
            return self._account(m.group(1))
        if path == self.eth_base:
            return self._coll(path, "#EthernetInterfaceCollection.EthernetInterfaceCollection",
                              "Ethernet Network Interface Collection", [self.eth_id])
        if path == "%s/%s" % (self.eth_base, self.eth_id):
            return self._eth()
        if v == "dell" and path == self.attr_path:
            return self._dell_attributes()
        return None

    def _coll(self, path, type_, name, ids):
        return {"@odata.id": path, "@odata.type": type_, "Name": name,
                "Members@odata.count": len(ids),
                "Members": [{"@odata.id": "%s/%s" % (path, i)} for i in ids]}

    def _account(self, aid):
        a = self.accounts[aid]
        path = "%s/%s" % (self.acct_base, aid)
        role = self.role_of(a)
        body = self._odata(path, "#ManagerAccount.v1_3_0.ManagerAccount", aid, "User Account",
                           UserName=a["UserName"], RoleId=role,
                           Links={"Role": {"@odata.id": "%s/%s" % (self.role_base, role)}} if role in ROLES else {})
        if self.vendor == "dell":
            body.update(Enabled=a["Enabled"], Locked=a["Locked"], Password=None)
        else:
            body["Oem"] = {"Hpe": {"LoginName": a["LoginName"],
                                   "Privileges": dict(a["Privileges"])}}
        return body

    def _dell_ad_mappings(self):
        out = []
        for i in range(1, DELL_AD_GROUPS + 1):
            name = self.attrs["ADGroup.%d.Name" % i]
            if name:
                dom = self.attrs["ADGroup.%d.Domain" % i]
                out.append({"RemoteGroup": "%s@%s" % (name, dom) if dom else name,
                            "LocalRole": DELL_PRIV_REV.get(self.attrs["ADGroup.%d.Privilege" % i], "None")})
        return out

    def _account_service(self):
        v = self.vendor
        pw = DELL_PW if v == "dell" else HPE_PW
        body = self._odata("/redfish/v1/AccountService", "#AccountService.v1_10_0.AccountService",
                           "AccountService", "Account Service", ServiceEnabled=True,
                           MinPasswordLength=pw[0], MaxPasswordLength=pw[1],
                           AuthFailureLoggingThreshold=3,
                           Accounts={"@odata.id": self.acct_base}, Roles={"@odata.id": self.role_base},
                           Status={"State": "Enabled", "Health": "OK"})
        if v == "dell":
            a = self.attrs
            body["ActiveDirectory"] = {
                "ServiceEnabled": a["ActiveDirectory.1.Enable"] == "Enabled",
                "ServiceAddresses": [x for x in (a["ActiveDirectory.1.DomainController%d" % i] for i in (1, 2, 3)) if x],
                "Authentication": {"AuthenticationType": "UsernameAndPassword", "Username": None, "Password": None},
                "RemoteRoleMapping": self._dell_ad_mappings()}
            body["LDAP"] = {"ServiceEnabled": False, "ServiceAddresses": [], "RemoteRoleMapping": []}
        else:
            d = self.hpe_dir
            mode = "Disabled" if not (d["ActiveDirectory"]["ServiceEnabled"] or d["LDAP"]["ServiceEnabled"]) \
                else "DefaultSchema"
            body["LocalAccountAuth"] = "Enabled"
            for key in ("ActiveDirectory", "LDAP"):
                s = d[key]
                block = {"ServiceEnabled": s["ServiceEnabled"], "ServiceAddresses": list(s["ServiceAddresses"]),
                         "Authentication": {"AuthenticationType": "UsernameAndPassword",
                                            "Username": s["Username"], "Password": None},
                         "RemoteRoleMapping": copy.deepcopy(s["RemoteRoleMapping"])}
                if key == "LDAP":
                    block["LDAPService"] = {"SearchSettings": {
                        "BaseDistinguishedNames": list(s["BaseDistinguishedNames"]),
                        "UsernameAttribute": s["UsernameAttribute"], "GroupsAttribute": s["GroupsAttribute"]}}
                body[key] = block
            body["Oem"] = {"Hpe": {"DirectorySettings": {
                "LdapAuthenticationMode": mode, "LdapServerPort": d["LdapServerPort"],
                "LdapCaCertificateLoaded": False}}}
        return body

    def _eth(self):
        n, e = self.net, self._eff()
        path = "%s/%s" % (self.eth_base, self.eth_id)
        addr = {"Address": e["address"], "SubnetMask": e["netmask"], "Gateway": e["gateway"],
                "AddressOrigin": "DHCP" if n["dhcp"] else "Static"}
        s = n["static"]
        return self._odata(
            path, "#EthernetInterface.v1_6_0.EthernetInterface", self.eth_id,
            "Manager Dedicated Network Interface", MACAddress=n["mac"], PermanentMACAddress=n["mac"],
            LinkStatus="LinkUp", SpeedMbps=1000, InterfaceEnabled=True, Status={"State": "Enabled", "Health": "OK"},
            DHCPv4={"DHCPEnabled": n["dhcp"]}, IPv4Addresses=[addr],
            IPv4StaticAddresses=[{"Address": s["address"], "SubnetMask": s["netmask"], "Gateway": s["gateway"],
                                  "AddressOrigin": "Static"}],
            NameServers=list(n["dns"]), StaticNameServers=list(n["dns"]))

    def _dell_attributes(self):
        n, e = self.net, self._eff()
        attrs = dict(self.attrs)
        attrs.update({"IPv4.1.Enable": "Enabled", "IPv4.1.DHCPEnable": "Enabled" if n["dhcp"] else "Disabled",
                      "IPv4.1.Address": e["address"], "IPv4.1.Netmask": e["netmask"],
                      "IPv4.1.Gateway": e["gateway"], "IPv4.1.DNS1": n["dns"][0] if n["dns"] else "",
                      "IPv4.1.DNS2": n["dns"][1] if len(n["dns"]) > 1 else "",
                      "IPv4.1.DNSFromDHCP": "Disabled"})
        return self._odata(self.attr_path, "#DellAttributes.v1_0_0.DellAttributes", "Attributes",
                           "Manager Attributes", Attributes=dict(sorted(attrs.items())),
                           AttributeRegistry="ManagerAttributeRegistry.v1_0_0")

    # -- request entry point ----------------------------------------------------

    def owns(self, path):
        return (path == "/redfish/v1/AccountService" or path.startswith(self.acct_base)
                or path.startswith(self.role_base) or path.startswith(self.eth_base)
                or (self.vendor == "dell" and path == self.attr_path))

    def handle(self, method, path, body, headers, actor):
        """Return None if path isn't ours, else (status, body, extra_headers)."""
        if not self.owns(path):
            return None
        try:
            current = self.render(path)
            if current is None:
                raise fail(404, "ResourceNotFound", ("Resource", path))
            etag = _etag(self.vendor, current)
            if method == "GET":
                return 200, current, {"ETag": etag}
            if method in ("PATCH", "DELETE", "POST") and not self._can(
                    actor, "manager" if path.startswith(self.eth_base) or path == self.attr_path else "users"):
                raise fail(403, "InsufficientPrivilege")
            if method == "POST":
                return self._post(path, body)
            if method == "DELETE":
                return self._delete(path)
            if method == "PATCH":
                im = headers.get("If-Match")
                if im and im != "*" and im.removeprefix("W/") != etag.removeprefix("W/"):
                    raise fail(412, "PreconditionFailed")
                if not isinstance(body, dict):
                    raise fail(400, "MalformedJSON")
                return self._patch(path, body)
            raise fail(405, "ActionNotSupported", (method,))
        except RfError as e:
            return e.status, self._envelope(e.messages), {}

    def _envelope(self, messages, ok=False):
        if self.vendor == "dell" and ok:
            return {"@Message.ExtendedInfo": messages}
        code = "Base.1.12.GeneralError" if self.vendor == "dell" else "iLO.0.10.ExtendedInfo"
        text = ("A general error has occurred. See ExtendedInfo for more information"
                if self.vendor == "dell" else "See @Message.ExtendedInfo for more information.")
        return {"error": {"code": code, "message": text, "@Message.ExtendedInfo": messages}}

    def _done(self, path, status=200, headers=None):
        res = self.render(path)
        h = dict(headers or {})
        if res is not None:
            h["ETag"] = _etag(self.vendor, res)
        return status, self._envelope([ext("Success")], ok=True), h

    # -- PATCH dispatch -----------------------------------------------------------

    def _patch(self, path, body):
        if path == "/redfish/v1/AccountService":
            return self._patch_account_service(path, body)
        if path.startswith(self.acct_base + "/"):
            return self._patch_account(path, body)
        if path == "%s/%s" % (self.eth_base, self.eth_id):
            return self._patch_eth(path, body)
        if self.vendor == "dell" and path == self.attr_path:
            return self._patch_dell_attrs(path, body)
        raise RfError(405, ext("PropertyNotWritable", (path,)))

    def _unknown(self, body, allowed, prefix=""):
        errs = [ext("PropertyUnknown", (prefix + k,), ["#" + prefix + k]) for k in body if k not in allowed]
        if errs:
            raise RfError(400, *errs)

    # -- accounts ---------------------------------------------------------------

    def _check_user(self, name):
        ok = isinstance(name, str) and (DELL_USER_RE.fullmatch(name) if self.vendor == "dell"
                                         else 1 <= len(name) <= HPE_USER_MAX and name.isprintable())
        if not ok:
            raise fail(400, "PropertyValueFormatError", (name, "UserName"), ["#ManagerAccount/UserName"])

    def _check_pw(self, pw):
        lo, hi = DELL_PW if self.vendor == "dell" else HPE_PW
        if not isinstance(pw, str) or not lo <= len(pw) <= hi:
            raise fail(400, "PropertyValueFormatError", ("********", "Password"), ["#ManagerAccount/Password"])

    def _note_revoked(self, old, new):
        """Remember users whose sessions end: removed, renamed, disabled, locked or re-passworded."""
        for aid, a in old.items():
            if not a["UserName"]:
                continue
            b = new.get(aid)
            if (b is None or b["UserName"] != a["UserName"] or b["Password"] != a["Password"]
                    or not b.get("Enabled", True) or b.get("Locked")):
                self.revoked.add(a["UserName"])

    def take_revoked(self):
        out, self.revoked = self.revoked, set()
        return out

    def _ensure_admin_remains(self, accounts):
        for a in accounts.values():
            if a["UserName"] and a.get("Enabled", True) and self.role_of(a) == "Administrator":
                return
        raise fail(400, "PropertyValueConflict", ("RoleId", "Enabled"))

    def _patch_account(self, path, body):
        aid = path.rsplit("/", 1)[1]
        if self.vendor == "dell":
            if aid == "1":    # the anonymous slot is fixed
                raise RfError(400, *[ext("PropertyNotWritable", (k,), ["#" + k]) for k in body])
            self._unknown(body, {"UserName", "Password", "RoleId", "Enabled", "Locked"})
        else:
            self._unknown(body, {"UserName", "Password", "RoleId", "Oem"})
        new = copy.deepcopy(self.accounts)
        a = new[aid]
        if "UserName" in body:
            if body["UserName"] == "" and self.vendor == "dell":
                a.update(UserName="", Password="", RoleId="None", Enabled=False, Locked=False)
            else:
                self._check_user(body["UserName"])
                a["UserName"] = body["UserName"]
                if self.vendor == "hpe":
                    a["LoginName"] = body["UserName"]
        if "Password" in body:
            self._check_pw(body["Password"])
            a["Password"] = body["Password"]
        if "RoleId" in body:
            r = body["RoleId"]
            if r not in ROLES + (("None",) if self.vendor == "dell" else ()):
                raise fail(400, "PropertyValueNotInList", (r, "RoleId"), ["#ManagerAccount/RoleId"])
            if self.vendor == "dell":
                a["RoleId"] = r
            else:
                a["Privileges"] = _hpe_privs(r)
        if self.vendor == "dell":
            for k in ("Enabled", "Locked"):
                if k in body:
                    if not isinstance(body[k], bool):
                        raise fail(400, "PropertyValueTypeError", (body[k], k))
                    a[k] = body[k]
        elif "Oem" in body:
            hpe = (body["Oem"] or {}).get("Hpe") if isinstance(body["Oem"], dict) else None
            if not isinstance(hpe, dict):
                raise fail(400, "PropertyValueTypeError", (body["Oem"], "Oem"))
            self._unknown(hpe, {"LoginName", "Privileges"}, "Oem/Hpe/")
            if "LoginName" in hpe:
                a["LoginName"] = str(hpe["LoginName"])
            for k, val in (hpe.get("Privileges") or {}).items():
                if k not in HPE_PRIVS:
                    raise fail(400, "PropertyUnknown", ("Oem/Hpe/Privileges/" + k,))
                if not isinstance(val, bool):
                    raise fail(400, "PropertyValueTypeError", (val, k))
                a["Privileges"][k] = val
        self._unique(new)
        self._ensure_admin_remains(new)
        self._note_revoked(self.accounts, new)
        self.accounts = new
        return self._done(path)

    def _unique(self, accounts):
        names = [a["UserName"] for i, a in accounts.items() if a["UserName"]]
        if len(names) != len(set(names)):
            raise fail(400, "ResourceAlreadyExists")

    def _post(self, path, body):
        if path != self.acct_base or self.vendor != "hpe":
            raise RfError(405, ext("ActionNotSupported", ("POST",)))
        if not isinstance(body, dict):
            raise fail(400, "MalformedJSON")
        self._unknown(body, {"UserName", "Password", "RoleId", "Oem"})
        for k in ("UserName", "Password"):
            if k not in body:
                raise fail(400, "PropertyMissing", (k,), ["#ManagerAccount/" + k])
        self._check_user(body["UserName"])
        self._check_pw(body["Password"])
        if len(self.accounts) >= HPE_MAX_ACCOUNTS:
            raise fail(400, "CreateLimitReachedForResource")
        role = body.get("RoleId", "ReadOnly")
        if role not in ROLES:
            raise fail(400, "PropertyValueNotInList", (role, "RoleId"))
        acct = self._hpe_account(body["UserName"], body["Password"], role)
        hpe = (body.get("Oem") or {}).get("Hpe") or {}
        if "LoginName" in hpe:
            acct["LoginName"] = str(hpe["LoginName"])
        for k, val in (hpe.get("Privileges") or {}).items():
            if k not in HPE_PRIVS or not isinstance(val, bool):
                raise fail(400, "PropertyUnknown", ("Oem/Hpe/Privileges/" + k,))
            acct["Privileges"][k] = val
        new = dict(self.accounts)
        aid = str(self.next_id)
        new[aid] = acct
        self._unique(new)
        self.next_id += 1
        self.accounts = new
        loc = "%s/%s" % (self.acct_base, aid)
        return self._done(loc, 201, {"Location": loc})

    def _delete(self, path):
        m = re.fullmatch(re.escape(self.acct_base) + r"/([^/]+)", path)
        if self.vendor != "hpe" or not m:
            raise RfError(405, ext("ActionNotSupported", ("DELETE",)))
        new = {k: v for k, v in self.accounts.items() if k != m.group(1)}
        self._ensure_admin_remains(new)
        self._note_revoked(self.accounts, new)
        self.accounts = new
        return 200, self._envelope([ext("Success")], ok=True), {}

    # -- HPE AccountService -----------------------------------------------------

    def _patch_account_service(self, path, body):
        if self.vendor == "dell":
            return self._patch_dell_account_service(path, body)
        self._unknown(body, {"LocalAccountAuth", "ActiveDirectory", "LDAP", "Oem"})
        d = copy.deepcopy(self.hpe_dir)
        if "LocalAccountAuth" in body and body["LocalAccountAuth"] != "Enabled":
            # Directory logins are not simulated, so turning local accounts off
            # would lock every client out of the mock until it is restarted.
            raise fail(400, "PropertyValueNotInList", (body["LocalAccountAuth"], "LocalAccountAuth"),
                       ["#LocalAccountAuth"])
        for key in ("ActiveDirectory", "LDAP"):
            if key in body:
                self._hpe_directory(d, key, body[key])
        oem = body.get("Oem")
        if oem is not None:
            mode = (((oem or {}).get("Hpe") or {}).get("DirectorySettings") or {}).get("LdapAuthenticationMode")
            if mode is not None and mode not in ("Disabled", "DefaultSchema", "ExtendedSchema"):
                raise fail(400, "PropertyValueNotInList", (mode, "Oem/Hpe/DirectorySettings/LdapAuthenticationMode"))
            if mode == "Disabled":
                d["ActiveDirectory"]["ServiceEnabled"] = d["LDAP"]["ServiceEnabled"] = False
        if d["ActiveDirectory"]["ServiceEnabled"] and d["LDAP"]["ServiceEnabled"]:
            raise fail(400, "PropertyValueConflict", ("LDAP/ServiceEnabled", "ActiveDirectory/ServiceEnabled"))
        self.hpe_dir = d
        return self._done(path)

    def _hpe_directory(self, d, key, patch):
        state = d[key]
        if not isinstance(patch, dict):
            raise fail(400, "PropertyValueTypeError", (patch, key))
        allowed = {"ServiceEnabled", "ServiceAddresses", "Authentication", "RemoteRoleMapping"}
        if key == "LDAP":
            allowed.add("LDAPService")
        self._unknown(patch, allowed, key + "/")
        if "ServiceEnabled" in patch:
            if not isinstance(patch["ServiceEnabled"], bool):
                raise fail(400, "PropertyValueTypeError", (patch["ServiceEnabled"], key + "/ServiceEnabled"))
            state["ServiceEnabled"] = patch["ServiceEnabled"]
        if "ServiceAddresses" in patch:
            addrs = patch["ServiceAddresses"]
            if not isinstance(addrs, list) or len(addrs) > 4 or not all(isinstance(a, str) and a for a in addrs):
                raise fail(400, "PropertyValueFormatError", (addrs, key + "/ServiceAddresses"))
            state["ServiceAddresses"] = addrs
            # iLO derives the (read-only) port from a "host:port" address.
            for a in addrs:
                m = re.fullmatch(r"[^:]+:(\d{1,5})", a)
                if m:
                    if not 1 <= int(m.group(1)) <= 65535:
                        raise fail(400, "PropertyValueFormatError", (a, key + "/ServiceAddresses"))
                    d["LdapServerPort"] = int(m.group(1))
        auth = patch.get("Authentication")
        if auth is not None:
            self._unknown(auth, {"AuthenticationType", "Username", "Password"}, key + "/Authentication/")
            if "Username" in auth:
                state["Username"] = str(auth["Username"])
            if "Password" in auth:
                state["Password"] = str(auth["Password"])
        if key == "LDAP" and "LDAPService" in patch:
            ss = (patch["LDAPService"] or {}).get("SearchSettings") or {}
            for k, dest in (("BaseDistinguishedNames", "BaseDistinguishedNames"),
                            ("UsernameAttribute", "UsernameAttribute"), ("GroupsAttribute", "GroupsAttribute")):
                if k in ss:
                    state[dest] = ss[k]
        if "RemoteRoleMapping" in patch:
            state["RemoteRoleMapping"] = self._mappings(patch["RemoteRoleMapping"], HPE_AD_GROUPS,
                                                         key + "/RemoteRoleMapping")
        if state["ServiceEnabled"] and not state["ServiceAddresses"]:
            raise fail(400, "PropertyValueConflict", (key + "/ServiceEnabled", key + "/ServiceAddresses"))

    def _mappings(self, value, limit, prop):
        if not isinstance(value, list):
            raise fail(400, "PropertyValueTypeError", (value, prop))
        if len(value) > limit:
            raise fail(400, "CreateLimitReachedForResource")
        out, seen = [], set()
        for i, item in enumerate(value):
            if not isinstance(item, dict):
                raise fail(400, "PropertyValueTypeError", (item, "%s/%d" % (prop, i)))
            self._unknown(item, {"RemoteGroup", "LocalRole"}, "%s/%d/" % (prop, i))
            grp, role = item.get("RemoteGroup"), item.get("LocalRole")
            if not isinstance(grp, str) or not grp.strip():
                raise fail(400, "PropertyMissing", ("RemoteGroup",), ["#%s/%d/RemoteGroup" % (prop, i)])
            if role not in ROLES:
                raise fail(400, "PropertyValueNotInList", (role, "LocalRole"), ["#%s/%d/LocalRole" % (prop, i)])
            if grp.lower() in seen:
                raise fail(400, "ResourceAlreadyExists")
            seen.add(grp.lower())
            out.append({"RemoteGroup": grp, "LocalRole": role})
        return out

    # -- Dell AccountService (iDRAC10 only) -------------------------------------

    def _patch_dell_account_service(self, path, body):
        self._unknown(body, {"ActiveDirectory", "LDAP"})
        if "LDAP" in body:
            raise fail(400, "PropertyNotWritable", ("LDAP",), ["#LDAP"])
        ad = body.get("ActiveDirectory")
        if self.gen < 10 and ad is not None:
            raise fail(400, "PropertyNotWritable", ("ActiveDirectory",), ["#ActiveDirectory"])
        if not isinstance(ad, dict):
            raise fail(400, "PropertyValueTypeError", (ad, "ActiveDirectory"))
        self._unknown(ad, {"ServiceEnabled", "ServiceAddresses", "RemoteRoleMapping"}, "ActiveDirectory/")
        attrs = {}
        if "ServiceEnabled" in ad:
            if not isinstance(ad["ServiceEnabled"], bool):
                raise fail(400, "PropertyValueTypeError", (ad["ServiceEnabled"], "ActiveDirectory/ServiceEnabled"))
            attrs["ActiveDirectory.1.Enable"] = "Enabled" if ad["ServiceEnabled"] else "Disabled"
        if "ServiceAddresses" in ad:
            addrs = ad["ServiceAddresses"]
            if not isinstance(addrs, list) or len(addrs) > 3 or not all(isinstance(a, str) for a in addrs):
                raise fail(400, "PropertyValueFormatError", (addrs, "ActiveDirectory/ServiceAddresses"))
            for i in (1, 2, 3):
                attrs["ActiveDirectory.1.DomainController%d" % i] = addrs[i - 1] if i <= len(addrs) else ""
        if "RemoteRoleMapping" in ad:
            maps = self._mappings(ad["RemoteRoleMapping"], DELL_AD_GROUPS, "ActiveDirectory/RemoteRoleMapping")
            for i in range(1, DELL_AD_GROUPS + 1):
                name = dom = ""
                priv = "0"
                if i <= len(maps):
                    name, _, dom = maps[i - 1]["RemoteGroup"].partition("@")
                    priv = DELL_PRIV[maps[i - 1]["LocalRole"]]
                attrs.update({"ADGroup.%d.Name" % i: name, "ADGroup.%d.Domain" % i: dom,
                              "ADGroup.%d.Privilege" % i: priv})
        self._apply_dell_attrs(attrs)
        return self._done(path)

    # -- Dell Attributes ----------------------------------------------------------

    _ENABLE = {"Enabled", "Disabled"}

    def _patch_dell_attrs(self, path, body):
        self._unknown(body, {"Attributes"})
        attrs = body.get("Attributes")
        if not isinstance(attrs, dict) or not attrs:
            raise fail(400, "PropertyMissing", ("Attributes",), ["#Attributes"])
        self._apply_dell_attrs(attrs)
        return self._done(path)

    def _apply_dell_attrs(self, attrs):
        known = set(self._dell_attributes()["Attributes"])
        errs = [ext("PropertyUnknown", ("Attributes/" + k,), ["#Attributes/" + k]) for k in attrs if k not in known]
        if errs:
            raise RfError(400, *errs)
        new_net = copy.deepcopy(self.net)
        new_attrs = dict(self.attrs)
        static_changed = False
        for k, val in attrs.items():
            name = "Attributes/" + k
            if k in ("IPv4.1.Enable", "IPv4.1.DNSFromDHCP"):
                if val not in (("Enabled",) if k == "IPv4.1.Enable" else self._ENABLE):
                    raise fail(400, "PropertyValueNotInList", (val, name), ["#" + name])
            elif k == "IPv4.1.DHCPEnable":
                if val not in self._ENABLE:
                    raise fail(400, "PropertyValueNotInList", (val, name), ["#" + name])
                new_net["dhcp"] = val == "Enabled"
            elif k in ("IPv4.1.Address", "IPv4.1.Gateway"):
                new_net["static"]["address" if k.endswith("Address") else "gateway"] = _ipv4(val, name)
                static_changed = True
            elif k == "IPv4.1.Netmask":
                new_net["static"]["netmask"] = _mask(val, name)
                static_changed = True
            elif k in ("IPv4.1.DNS1", "IPv4.1.DNS2"):
                dns = list(new_net["dns"]) + [""] * 2
                dns[int(k[-1]) - 1] = _ipv4(val, name, allow_empty=True)
                new_net["dns"] = [d for d in dns[:2] if d]
            elif k in ("ActiveDirectory.1.Enable", "ActiveDirectory.1.CertValidationEnable"):
                if val not in self._ENABLE:
                    raise fail(400, "PropertyValueNotInList", (val, name), ["#" + name])
                new_attrs[k] = val
            elif k == "ActiveDirectory.1.Schema":
                if val not in ("Extended Schema", "Standard Schema"):
                    raise fail(400, "PropertyValueNotInList", (val, name), ["#" + name])
                new_attrs[k] = val
            elif k == "ActiveDirectory.1.AuthTimeout":
                if not isinstance(val, int) or isinstance(val, bool) or not 15 <= val <= 300:
                    raise fail(400, "PropertyValueFormatError", (val, name), ["#" + name])
                new_attrs[k] = val
            elif re.fullmatch(r"ADGroup\.\d\.Privilege", k):
                if not isinstance(val, str) or not val.isdigit() or int(val) > 511:
                    raise fail(400, "PropertyValueFormatError", (val, name), ["#" + name])
                new_attrs[k] = str(int(val))
            else:   # free-text attributes
                if not isinstance(val, str) or len(val) > 254:
                    raise fail(400, "PropertyValueFormatError", (val, name), ["#" + name])
                new_attrs[k] = val
        if new_net["dhcp"] and static_changed:
            raise fail(400, "IDRAC.2.8.ISM0013", (), ["#Attributes/IPv4.1.Address"])
        self._finish_net(new_net)
        if new_attrs["ActiveDirectory.1.Enable"] == "Enabled" and not new_attrs["ActiveDirectory.1.DomainController1"]:
            raise fail(400, "PropertyValueConflict", ("ActiveDirectory.1.Enable", "ActiveDirectory.1.DomainController1"))
        self.attrs = new_attrs
        self.net = new_net

    # -- network ---------------------------------------------------------------

    def _finish_net(self, net):
        s = net["static"]
        _check_subnet(s["address"], s["netmask"], s["gateway"])

    def _patch_eth(self, path, body):
        if self.vendor == "dell" and self.gen < 10:
            # iDRAC9 manages these through Attributes; the standard resource
            # rejects the properties (see community reports for DHCPv4).
            errs = [ext("PropertyUnknown", (k,), ["#" + k]) for k in body if k == "DHCPv4"]
            if self.net["dhcp"] and "IPv4Addresses" in body:
                errs.append(ext("IDRAC.2.8.ISM0013", (), ["#IPv4Addresses"]))
            elif "IPv4Addresses" in body or "IPv4StaticAddresses" in body:
                errs.append(ext("PropertyNotWritable", ("IPv4Addresses",), ["#IPv4Addresses"]))
            raise RfError(400, *(errs or [ext("PropertyNotWritable", (", ".join(body),))]))
        self._unknown(body, {"DHCPv4", "IPv4StaticAddresses", "StaticNameServers"})
        new = copy.deepcopy(self.net)
        if "DHCPv4" in body:
            dh = body["DHCPv4"]
            self._unknown(dh if isinstance(dh, dict) else {}, {"DHCPEnabled"}, "DHCPv4/")
            if not isinstance(dh, dict) or not isinstance(dh.get("DHCPEnabled"), bool):
                raise fail(400, "PropertyValueTypeError", (dh, "DHCPv4/DHCPEnabled"))
            new["dhcp"] = dh["DHCPEnabled"]
        if "IPv4StaticAddresses" in body:
            lst = body["IPv4StaticAddresses"]
            if not isinstance(lst, list) or len(lst) != 1 or not isinstance(lst[0], dict):
                raise fail(400, "PropertyValueFormatError", (lst, "IPv4StaticAddresses"))
            self._unknown(lst[0], {"Address", "SubnetMask", "Gateway", "AddressOrigin"}, "IPv4StaticAddresses/0/")
            for src, dst, fn in (("Address", "address", _ipv4), ("SubnetMask", "netmask", _mask),
                                 ("Gateway", "gateway", _ipv4)):
                if src in lst[0]:
                    new["static"][dst] = fn(lst[0][src], "IPv4StaticAddresses/0/" + src)
            if self.vendor == "dell" and new["dhcp"]:
                raise fail(400, "IDRAC.2.8.ISM0013", (), ["#IPv4StaticAddresses"])
        if "StaticNameServers" in body:
            ns = body["StaticNameServers"]
            if not isinstance(ns, list) or len(ns) > 3:
                raise fail(400, "PropertyValueFormatError", (ns, "StaticNameServers"))
            new["dns"] = [_ipv4(x, "StaticNameServers") for x in ns]
        self._finish_net(new)
        self.net = new
        return self._done(path)

