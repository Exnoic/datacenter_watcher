"""Write access to a BMC over Redfish: AD group role mappings and management IP.

Dell iDRAC and HPE iLO are told apart by discovery, not by hardcoded paths:

* Access groups: Dell writes ADGroup.N.Name/Privilege on the Manager's Attributes
  (iDRAC9 and 10); HPE PATCHes AccountService ActiveDirectory.RemoteRoleMapping.
* Management IP: Dell with IPv4.1.* attributes (iDRAC9) uses those; otherwise the
  first EthernetInterface of the first Manager gets IPv4StaticAddresses + DHCP off.

Changing the IP drops our connection, so the caller must verify at the new address
with `verify_network`.
"""

import http.client
import ipaddress
import logging
import os
import time
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from redfish.rest.v1 import JsonDecodingError, RetriesExhaustedError, ServerDownOrUnreachableError

from errors import AuthFailed, BadResponse, DeviceError, NotFound, raise_for_status
from redfish_api import BMC_CA_FILE, BMC_SCHEME, ROOT, _client, detect_vendor

log = logging.getLogger(__name__)

# iDRAC privilege bitmasks for ADGroup.N.Privilege
DELL_PRIVILEGE = {"Administrator": 511, "Operator": 499, "ReadOnly": 1}
HPE_MAX_GROUPS = 6
DELL_AD_SLOTS = 5


# Configuration writes carry admin passwords, so they default to https + session auth.
# CONFIG_ALLOW_INSECURE=1 permits http and basic auth (lab and mock BMCs only).
INSECURE = os.getenv("CONFIG_ALLOW_INSECURE", "").lower() in ("1", "true", "yes")
_warned_unverified = False


class ConfigError(DeviceError):
    """The BMC refused or does not support the requested change."""


class ChangeDropped(DeviceError):
    """The connection died while sending a change; the BMC may or may not have applied it.

    Expected when a BMC changes its own address or resets itself.
    """


def secure_url(address: str) -> str:
    """'host:port' -> 'https://host:port'. Plain http is refused unless INSECURE."""
    if "://" not in address:
        return f"{BMC_SCHEME}://{address}" if INSECURE else f"https://{address}"
    if address.startswith("http://") and not INSECURE:
        raise ConfigError("Configuration requires https (set CONFIG_ALLOW_INSECURE=1 for lab BMCs)")
    return address


@dataclass(frozen=True)
class Network:
    ip: str
    netmask: str
    gateway: str


def validate_network(net: Network) -> None:
    """Raise ValueError unless ip/netmask/gateway form a sane static IPv4 setup."""
    try:
        iface = ipaddress.IPv4Interface(f"{net.ip}/{net.netmask}")
        gateway = ipaddress.IPv4Address(net.gateway)
    except (ipaddress.AddressValueError, ipaddress.NetmaskValueError, ValueError) as error:
        raise ValueError(f"Invalid network settings: {error}") from error
    if iface.network.prefixlen in (0, 31, 32):
        raise ValueError("Netmask must leave room for hosts (/1 to /30)")
    if iface.ip in (iface.network.network_address, iface.network.broadcast_address):
        raise ValueError("IP address cannot be the network or broadcast address")
    if gateway not in iface.network or gateway == iface.ip:
        raise ValueError("Gateway must be a different address in the same subnet")
    if gateway in (iface.network.network_address, iface.network.broadcast_address):
        raise ValueError("Gateway cannot be the network or broadcast address")


def _ok(resp, path: str) -> dict[str, Any]:
    """Accept any 2xx (PATCH/POST answer 200, 202 or 204) and return the JSON body if any."""
    if HTTPStatus.OK <= resp.status < HTTPStatus.MULTIPLE_CHOICES:
        try:
            return resp.dict if resp.text else {}
        except (ValueError, JsonDecodingError):  # 2xx with a non-JSON body
            return {}
    raise_for_status(resp.status, path, resp.text)
    raise ConfigError(f"{path}: HTTP {resp.status}")  # raise_for_status passes only 200


def _get(client, path: str) -> dict[str, Any]:
    resp = client.get(path)
    if resp.status == HTTPStatus.NOT_FOUND:
        raise NotFound(path)
    raise_for_status(resp.status, path, resp.text)
    try:
        return resp.dict
    except Exception as error:
        raise BadResponse(path) from error


def _send(call, path: str) -> dict[str, Any]:
    try:
        return _ok(call(), path)
    except TimeoutError as error:
        raise ChangeDropped(f"{path}: timed out") from error
    except (RetriesExhaustedError, ServerDownOrUnreachableError, OSError,
            http.client.HTTPException) as error:
        raise ChangeDropped(f"{path}: connection lost") from error


def _patch(client, path: str, body: dict[str, Any]) -> dict[str, Any]:
    return _send(lambda: client.patch(path, body=body), path)


def _message_ids(body: dict[str, Any]) -> list[str]:
    """MessageIds from a Redfish response (HPE nests them under "error")."""
    infos = (body.get("error") or body).get("@Message.ExtendedInfo") or []
    return [str(i.get("MessageId", "")) for i in infos if isinstance(i, dict)]


def _first_member(client, collection_path: str) -> str:
    members = _get(client, collection_path).get("Members") or []
    if not members:
        raise NotFound(f"{collection_path} has no members")
    return members[0]["@odata.id"]


class BmcConfig:
    def __init__(self, address: str, username: str, password: str):
        global _warned_unverified
        if not BMC_CA_FILE and not _warned_unverified:
            _warned_unverified = True
            log.warning("BMC_CA_FILE is not set: BMC certificates are NOT verified for configuration writes")
        self.address = address
        self.client = _client(secure_url(address), username, password, secure=not INSECURE)
        self.root = _get(self.client, ROOT)
        self.vendor = detect_vendor(self.root)

    def close(self) -> None:
        try:
            self.client.logout()
        except Exception:  # best effort: the BMC may already have dropped the session
            log.debug("logout from %s failed", self.address, exc_info=True)

    # -- access groups ------------------------------------------------------

    def set_ad_groups(self, groups: list[dict[str, str]]) -> str:
        """Replace the AD group -> role mappings. Returns which mechanism was used.

        Only the group mappings are written; configuring the directory itself
        (domain controllers, enabling the service) is left as it is.
        """
        if self.vendor == "dell":
            return self._set_dell_attributes(groups)
        account_path = (self.root.get("AccountService") or {}).get("@odata.id")
        if not account_path:
            raise ConfigError("BMC exposes no AccountService")
        ad = _get(self.client, account_path).get("ActiveDirectory")
        if not isinstance(ad, dict) or "RemoteRoleMapping" not in ad:
            raise ConfigError("BMC does not support AD group mapping through Redfish")
        if len(groups) > HPE_MAX_GROUPS:
            raise ConfigError(f"iLO supports at most {HPE_MAX_GROUPS} AD groups")
        mappings = [{"RemoteGroup": g["name"], "LocalRole": g["role"]} for g in groups]
        _patch(self.client, account_path, {"ActiveDirectory": {"RemoteRoleMapping": mappings}})
        return "AccountService.ActiveDirectory.RemoteRoleMapping"

    def _manager(self) -> str:
        return _first_member(self.client, f"{ROOT}/Managers")

    def _set_dell_attributes(self, groups: list[dict[str, str]]) -> str:
        """iDRAC9 and 10 both accept ADGroup.N.* on the Manager's Attributes."""
        if len(groups) > DELL_AD_SLOTS:
            raise ConfigError(f"iDRAC supports at most {DELL_AD_SLOTS} AD groups")
        attrs: dict[str, Any] = {}
        for slot in range(1, DELL_AD_SLOTS + 1):
            group = groups[slot - 1] if slot <= len(groups) else None
            attrs[f"ADGroup.{slot}.Name"] = group["name"] if group else ""
            attrs[f"ADGroup.{slot}.Privilege"] = str(DELL_PRIVILEGE[group["role"]] if group else 0)
        _patch(self.client, f"{self._manager()}/Attributes", {"Attributes": attrs})
        return "Manager.Attributes.ADGroup"

    # -- network --------------------------------------------------------------

    def _ethernet_path(self) -> str:
        manager_doc = _get(self.client, self._manager())
        nic_collection = (manager_doc.get("EthernetInterfaces") or {}).get("@odata.id")
        if not nic_collection:
            raise ConfigError("Manager exposes no EthernetInterfaces")
        return _first_member(self.client, nic_collection)

    def set_network(self, net: Network) -> str:
        """Set a static IPv4 address (DHCP off). The BMC usually stops answering on the old IP.

        iDRAC9 only takes this through Manager Attributes (IPv4.1.*); iDRAC10 and
        iLO through the standard EthernetInterface.
        """
        if self.vendor == "dell":
            attributes_path = f"{self._manager()}/Attributes"
            attributes = _get(self.client, attributes_path).get("Attributes") or {}
            if "IPv4.1.Address" in attributes:
                _patch(self.client, attributes_path, {"Attributes": {
                    "IPv4.1.DHCPEnable": "Disabled", "IPv4.1.Address": net.ip,
                    "IPv4.1.Netmask": net.netmask, "IPv4.1.Gateway": net.gateway}})
                return "Manager.Attributes.IPv4"
        reply = _patch(self.client, self._ethernet_path(), {
            "DHCPv4": {"DHCPEnabled": False},
            "IPv4StaticAddresses": [
                {"Address": net.ip, "SubnetMask": net.netmask, "Gateway": net.gateway}]})
        if any("ResetRequired" in m for m in _message_ids(reply)):
            self._reset_manager()
        return "EthernetInterface.IPv4StaticAddresses"

    def _reset_manager(self) -> None:
        """iLO applies network changes only after a manager reset; the connection will drop."""
        manager = self._manager()
        actions = _get(self.client, manager).get("Actions") or {}
        target = (actions.get("#Manager.Reset") or {}).get("target")
        if not target:
            raise ConfigError("BMC needs a reset to apply the network change but offers no Manager.Reset action")
        _send(lambda: self.client.post(target, body={"ResetType": "GracefulRestart"}), target)

    def current_network(self) -> Network | None:
        nic = _get(self.client, self._ethernet_path())
        for key in ("IPv4Addresses", "IPv4StaticAddresses"):
            for item in nic.get(key) or []:
                if item.get("Address"):
                    return Network(item["Address"], item.get("SubnetMask", ""), item.get("Gateway", ""))
        return None


def split_address(address: str) -> tuple[str, str, str]:
    """'https://10.0.0.5:8443' -> ('https://', '10.0.0.5', ':8443'); scheme and port may be absent."""
    scheme, sep, rest = address.partition("://")
    prefix, hostport = (f"{scheme}://", rest) if sep else ("", scheme)
    host, colon, port = hostport.rpartition(":")
    return (prefix, host, f":{port}") if colon else (prefix, hostport, "")


def host_of(address: str) -> str:
    return split_address(address)[1]


def with_port(new_ip: str, old_address: str) -> str:
    """Keep the old address' scheme/port (the mocks listen on host:port)."""
    prefix, _, port = split_address(old_address)
    return f"{prefix}{new_ip}{port}"


def verify_network(  # noqa: PLR0913 - credentials, target and polling knobs are all independent
    address: str, username: str, password: str, expected: Network,
    *, timeout: float = 60.0, interval: float = 2.0,
) -> None:
    """Wait until the BMC answers at its new address and reports the new settings."""
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while True:
        try:
            bmc = BmcConfig(address, username, password)
            try:
                got = bmc.current_network()
            finally:
                bmc.close()
            if got and (got.ip, got.netmask, got.gateway) == (expected.ip, expected.netmask, expected.gateway):
                return
            last = ConfigError(f"BMC reports {got} instead of {expected}")
        except (AuthFailed, ConfigError):
            raise  # wrong password / refused address will not fix itself
        except DeviceError as error:
            last = error
        if time.monotonic() >= deadline:
            raise ConfigError(f"BMC not verified at {address} within {timeout:.0f}s: {last}") from last
        time.sleep(interval)
