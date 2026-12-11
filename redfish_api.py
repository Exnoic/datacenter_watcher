"""Redfish client for real BMCs (Dell iDRAC 9/10, HPE iLO 5/6) and the mocks.

Nothing is hardcoded to a resource id. Every poll walks the service the way
the Redfish spec intends: ServiceRoot -> Systems -> the first system ->
``Links.Chassis`` -> the chassis' ``Thermal``/``Power`` (or the newer
``ThermalSubsystem``/``PowerSubsystem``) links. iDRAC uses ids such as
``System.Embedded.1``, iLO uses ``1``; both work.

Whichever schema the BMC exposes, ``get_server_snapshot`` returns thermal and
power documents in the classic ``Thermal``/``Power`` shape, which is what
``faults.classify`` and the poller understand.

Configuration (environment):
    BMC_USER / BMC_PASSWORD  credentials (use a read-only BMC account)
    BMC_SCHEME               "http" (default, for the mocks) or "https"; a
                             server address may also carry its own scheme,
                             e.g. "https://10.0.0.5"
    BMC_CA_FILE              CA bundle to verify BMC certificates. Unset means
                             not verified, because BMCs ship self-signed certs.
    BMC_AUTH                 "session" (default; one X-Auth-Token session per
                             poll, falls back to basic if the BMC refuses to
                             create one) or "basic"
    BMC_TIMEOUT              seconds per request (default 10; iDRAC can be slow)
"""

import logging
import os
import re
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

import redfish
from redfish.rest.v1 import (
    InvalidCredentialsError,
    JsonDecodingError,
    RetriesExhaustedError,
    ServerDownOrUnreachableError,
    SessionCreationError,
)

from errors import (
    AuthFailed,
    BadResponse,
    ConnectionFailed,
    NotFound,
    ServiceUnavailable,
    check_bmc,
    with_retries,
)

log = logging.getLogger(__name__)

BMC_USER = os.getenv("BMC_USER", "admin")
BMC_PASSWORD = os.getenv("BMC_PASSWORD", "password")
BMC_SCHEME = os.getenv("BMC_SCHEME", "http")
BMC_CA_FILE = os.getenv("BMC_CA_FILE") or None
BMC_AUTH = os.getenv("BMC_AUTH", "session")
BMC_TIMEOUT = float(os.getenv("BMC_TIMEOUT", "10"))

ROOT = "/redfish/v1"
INTAKE_NAME = re.compile(r"inlet|intake|ambient", re.IGNORECASE)


def base_url(server_ip: str) -> str:
    """'host', 'host:port' or 'https://host' -> a base URL."""
    if "://" in server_ip:
        return server_ip.rstrip("/")
    return f"{BMC_SCHEME}://{server_ip}"


def _link(doc: dict[str, Any], key: str) -> str | None:
    value = doc.get(key)
    return value.get("@odata.id") if isinstance(value, dict) else None


def _first_link(doc: dict[str, Any], key: str) -> str | None:
    links = (doc.get("Links") or {}).get(key)
    if isinstance(links, list) and links:
        return links[0].get("@odata.id")
    return None


def detect_vendor(root: dict[str, Any]) -> str:
    oem = root.get("Oem") or {}
    text = f"{root.get('Vendor', '')} {root.get('Product', '')}".lower()
    if "Dell" in oem or "dell" in text or "idrac" in text:
        return "dell"
    if "Hpe" in oem or "Hp" in oem or "hpe" in text or "ilo" in text:
        return "hpe"
    return "generic"


@dataclass(frozen=True)
class Layout:
    """Where one BMC keeps what we poll, discovered from its own links."""

    vendor: str
    system: str
    thermal: str | None
    power: str | None
    thermal_subsystem: str | None
    power_subsystem: str | None


class Bmc:
    """One logged-in BMC connection (one session per poll)."""

    def __init__(self, server_ip: str, client: Any):
        self.server_ip = server_ip
        self.client = client
        self._root: dict[str, Any] | None = None

    def get(self, path: str) -> dict[str, Any]:
        try:
            resp = self.client.get(path)
        except RetriesExhaustedError as error:
            raise ConnectionFailed(self.server_ip) from error
        return check_bmc(resp, path)

    @property
    def root(self) -> dict[str, Any]:
        if self._root is None:
            self._root = self.get(ROOT)
        return self._root

    def _can_expand(self) -> bool:
        expand = (self.root.get("ProtocolFeaturesSupported") or {}).get("ExpandQuery") or {}
        return bool(expand.get("Levels") or expand.get("ExpandAll"))

    def members(self, collection_path: str) -> list[dict[str, Any]]:
        """Every member document of a collection.

        Uses ``$expand`` when the BMC advertises it (one request instead of
        one per member; iDRAC and iLO are slow per request), otherwise follows
        each member link.
        """
        if self._can_expand():
            try:
                doc = self.get(f"{collection_path}?$expand=.($levels=1)")
                members = doc.get("Members") or []
                if all(len(m) > 1 for m in members):
                    return members
            except (NotFound, BadResponse):
                pass
        doc = self.get(collection_path)
        return [self.get(m["@odata.id"]) for m in doc.get("Members") or []]

    def discover(self) -> Layout:
        root = self.root
        systems = _link(root, "Systems")
        if not systems:
            raise BadResponse(f"{ROOT}: no Systems link")
        member_ids = [m["@odata.id"] for m in self.get(systems).get("Members") or []]
        if not member_ids:
            raise BadResponse(systems)
        system = member_ids[0]
        system_doc = self.get(system)
        chassis_path = _first_link(system_doc, "Chassis")
        if chassis_path is None:
            chassis_link = _link(root, "Chassis")
            first = (self.get(chassis_link).get("Members") or [{}])[0] if chassis_link else {}
            chassis_path = first.get("@odata.id")
        if chassis_path is None:
            raise BadResponse(f"{system}: no chassis")
        chassis = self.get(chassis_path)
        return Layout(
            vendor=detect_vendor(root),
            system=system,
            thermal=_link(chassis, "Thermal"),
            power=_link(chassis, "Power"),
            thermal_subsystem=_link(chassis, "ThermalSubsystem"),
            power_subsystem=_link(chassis, "PowerSubsystem"),
        )

    # -- reading -------------------------------------------------------------

    def snapshot(self, layout: Layout) -> dict[str, Any]:
        system = self.get(layout.system)
        status = system.get("Status") or {}
        return {
            "health": status.get("HealthRollup") or status.get("Health") or "Unknown",
            "thermal": self._thermal(layout),
            "power": self._power(layout),
            "vendor": layout.vendor,
        }

    def _thermal(self, layout: Layout) -> dict[str, Any]:
        # The classic Thermal resource is preferred when present: it carries
        # thresholds. Newer BMCs (iDRAC 10, iLO 6) may only have the subsystem.
        if layout.thermal:
            return self.get(layout.thermal)
        if layout.thermal_subsystem:
            return self._thermal_from_subsystem(layout.thermal_subsystem)
        raise NotFound("Thermal")

    def _power(self, layout: Layout) -> dict[str, Any]:
        if layout.power:
            return self.get(layout.power)
        if layout.power_subsystem:
            return self._power_from_subsystem(layout.power_subsystem)
        raise NotFound("Power")

    def _thermal_from_subsystem(self, path: str) -> dict[str, Any]:
        sub = self.get(path)
        fans = []
        fans_path = _link(sub, "Fans")
        for fan in self.members(fans_path) if fans_path else []:
            fans.append(normalize_fan(fan))
        temps = []
        metrics_path = _link(sub, "ThermalMetrics")
        if metrics_path:
            temps = normalize_temperatures(self.get(metrics_path))
        return {
            "Temperatures": temps,
            "Fans": fans,
            "Redundancy": normalize_redundancy(sub.get("FanRedundancy"), "Fan Redundancy"),
        }

    def _power_from_subsystem(self, path: str) -> dict[str, Any]:
        sub = self.get(path)
        supplies_path = _link(sub, "PowerSupplies")
        supplies = [
            {"Name": p.get("Name") or p.get("Id") or "PSU", "Status": p.get("Status") or {}}
            for p in (self.members(supplies_path) if supplies_path else [])
        ]
        return {
            "PowerSupplies": supplies,
            "Voltages": [],
            "Redundancy": normalize_redundancy(sub.get("PowerSupplyRedundancy"), "PSU Redundancy"),
        }


# -- newer-schema -> classic-shape converters (pure, unit-tested) ---------------


def normalize_fan(fan: dict[str, Any]) -> dict[str, Any]:
    """A ThermalSubsystem Fan resource as a classic Thermal.Fans entry."""
    speed = fan.get("SpeedPercent") or {}
    rpm = speed.get("SpeedRPM")
    reading = rpm if rpm is not None else speed.get("Reading")
    return {
        "Name": fan.get("Name") or fan.get("Id") or "Fan",
        "Reading": reading,
        "ReadingUnits": "RPM" if rpm is not None else "Percent",
        "PhysicalContext": fan.get("PhysicalContext"),
        "Status": fan.get("Status") or {},
    }


def normalize_temperatures(metrics: dict[str, Any]) -> list[dict[str, Any]]:
    temps = []
    for item in metrics.get("TemperatureReadingsCelsius") or []:
        name = item.get("DeviceName") or "Temperature"
        context = item.get("PhysicalContext")
        if context is None and INTAKE_NAME.search(name):
            context = "Intake"
        temps.append({
            "Name": name,
            "ReadingCelsius": item.get("Reading"),
            "PhysicalContext": context,
            # ThermalMetrics has no per-sensor state; a null reading means
            # the sensor gave nothing, which classify treats as unknown.
            "Status": {"State": "Enabled" if item.get("Reading") is not None
                       else "UnavailableOffline"},
        })
    return temps


def normalize_redundancy(groups: Any, default_name: str) -> list[dict[str, Any]]:
    out = []
    for i, group in enumerate(groups or []):
        name = default_name if i == 0 else f"{default_name} {i + 1}"
        out.append({"Name": name, "Status": group.get("Status") or {}})
    return out


# -- connection and public API --------------------------------------------------


def _client(server_ip: str, username: str | None = None, password: str | None = None,
            secure: bool = False):
    """Log in to a BMC; credentials default to BMC_USER/BMC_PASSWORD (the poller's).

    secure=True (used for configuration writes) never falls back to basic auth, so the
    password is sent once at login instead of on every request.
    """
    try:
        client = redfish.redfish_client(
            base_url=base_url(server_ip),
            username=BMC_USER if username is None else username,
            password=BMC_PASSWORD if password is None else password,
            default_prefix=ROOT,
            cafile=BMC_CA_FILE,
            timeout=BMC_TIMEOUT,
            max_retry=1,
        )
        if secure:
            try:
                client.login(auth="session")
            except SessionCreationError as error:
                raise AuthFailed("BMC refused to create a session; basic auth is not used for configuration") from error
        elif BMC_AUTH == "basic":
            client.login(auth="basic")
        else:
            try:
                client.login(auth="session")
            except SessionCreationError:
                log.warning("%s refused to create a session; using basic auth", server_ip)
                client.login(auth="basic")
        return client

    except ServerDownOrUnreachableError as error:
        raise ServiceUnavailable(str(error)) from error
    except RetriesExhaustedError as error:
        raise ConnectionFailed(server_ip) from error
    except InvalidCredentialsError as error:
        raise AuthFailed(str(error)) from error
    except JsonDecodingError as error:
        raise BadResponse(server_ip) from error


_layouts: dict[str, Layout] = {}


def _snapshot_once(server_ip: str) -> dict[str, Any]:
    bmc = Bmc(server_ip, _client(server_ip))
    try:
        layout = _layouts.get(server_ip)
        if layout is not None:
            try:
                return bmc.snapshot(layout)
            except NotFound:
                _layouts.pop(server_ip, None)  # firmware update moved things: rediscover
        layout = bmc.discover()
        _layouts[server_ip] = layout
        return bmc.snapshot(layout)
    finally:
        with suppress(Exception):
            bmc.client.logout()


def get_server_snapshot(server_ip: str, retries: int = 3) -> dict[str, Any]:
    """Everything one poll needs: rollup health, thermal and power documents."""
    return with_retries(lambda: _snapshot_once(server_ip), retries)


def _system_once(server_ip: str) -> dict[str, Any]:
    bmc = Bmc(server_ip, _client(server_ip))
    try:
        return bmc.get(bmc.discover().system)
    finally:
        with suppress(Exception):
            bmc.client.logout()


def get_system(server_ip: str, retries: int = 3) -> dict[str, Any]:
    """The ComputerSystem document (used by seed.py to register servers)."""
    return with_retries(lambda: _system_once(server_ip), retries)
