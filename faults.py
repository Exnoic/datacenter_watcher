"""Turn raw Redfish Thermal/Power documents into fault keys.

A sensor that is offline (State "UnavailableOffline") or has no reading is
*unknown*, not broken: BMCs report such dropouts as Health "Critical" for a
few seconds, and a real failure shows up elsewhere (a reading of 0 RPM or
below its threshold, or lost redundancy).
"""

from dataclasses import dataclass, field
from typing import Any

OFFLINE = "UnavailableOffline"
RACK_WIDE_PREFIXES = ("psu:", "redundancy:")


def is_rack_wide(key: str) -> bool:
    """Power supply and redundancy faults can change a whole rack's cooling."""
    return key.startswith(RACK_WIDE_PREFIXES)


@dataclass
class Faults:
    faults: dict[str, str] = field(default_factory=dict)  # key -> message
    has_unknown: bool = False  # some sensor is offline: rollup health is untrusted


def _status(item: dict[str, Any]) -> tuple[str | None, str | None]:
    status = item.get("Status") or {}
    return status.get("State"), status.get("Health")


def _fan_fault(fan: dict[str, Any]) -> str | None:
    state, health = _status(fan)
    reading = fan.get("Reading")
    if state == OFFLINE or reading is None:
        return None  # unknown, not broken
    if state == "Absent":
        return None  # empty fan slot (common on iDRAC/iLO)
    low = fan.get("LowerThresholdCritical")
    # iLO reports fan speed in percent without thresholds, so its own
    # Critical health on a running fan is the only failure signal.
    failed = low is not None and reading <= low
    if reading == 0 or failed or (state == "Enabled" and health == "Critical"):
        name = fan.get("Name", "fan")
        units = fan.get("ReadingUnits") or "RPM"
        return f"{name} reports {reading} {units}"
    return None


def _redundancy_lost(red: dict[str, Any]) -> bool:
    state, health = _status(red)
    return state == "Enabled" and health not in (None, "OK")


def classify(thermal: dict[str, Any], power: dict[str, Any]) -> Faults:
    result = Faults()

    result.has_unknown = any(
        _status(item)[0] == OFFLINE
        for group in (
            thermal.get("Temperatures", []),
            thermal.get("Fans", []),
            power.get("Voltages", []),
            power.get("PowerSupplies", []),
        )
        for item in group
    )

    for fan in thermal.get("Fans", []):
        if message := _fan_fault(fan):
            result.faults[f"fan:{fan.get('Name', 'fan')}"] = message

    for psu in power.get("PowerSupplies", []):
        state, health = _status(psu)
        if state != OFFLINE and health == "Critical":
            name = psu.get("Name", "PSU")
            result.faults[f"psu:{name}"] = f"{name} has failed"

    for doc in (thermal, power):
        for red in doc.get("Redundancy", []):
            if _redundancy_lost(red):
                name = red.get("Name", "redundancy")
                result.faults[f"redundancy:{name}"] = f"{name} lost"

    return result
