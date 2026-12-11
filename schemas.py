"""Response shapes for the dashboard, decoupled from raw Redfish documents."""

from typing import Any

from pydantic import BaseModel


class Status(BaseModel):
    state: str | None = None
    health: str | None = None


def _status(item: dict[str, Any]) -> Status:
    raw = item.get("Status") or {}
    return Status(state=raw.get("State"), health=raw.get("Health"))


class TemperatureReading(BaseModel):
    name: str
    celsius: float | None
    context: str | None
    status: Status


class FanReading(BaseModel):
    name: str
    reading: float | None
    units: str | None
    status: Status


class PowerSupplyReading(BaseModel):
    name: str
    output_watts: float | None
    status: Status


class RedundancyReading(BaseModel):
    name: str
    mode: str | None
    status: Status


class LiveSensors(BaseModel):
    health: str
    temperatures: list[TemperatureReading]
    fans: list[FanReading]
    power_supplies: list[PowerSupplyReading]
    redundancy: list[RedundancyReading]

    @classmethod
    def from_snapshot(cls, snap: dict[str, Any]) -> "LiveSensors":
        thermal, power = snap["thermal"], snap["power"]
        return cls(
            health=snap["health"],
            temperatures=[
                TemperatureReading(
                    name=t.get("Name") or "Temperature", celsius=t.get("ReadingCelsius"),
                    context=t.get("PhysicalContext"), status=_status(t))
                for t in thermal.get("Temperatures", [])
            ],
            fans=[
                FanReading(name=f.get("Name") or "Fan", reading=f.get("Reading"),
                           units=f.get("ReadingUnits"), status=_status(f))
                for f in thermal.get("Fans", [])
            ],
            power_supplies=[
                PowerSupplyReading(name=p.get("Name") or "PSU", output_watts=p.get("PowerOutputWatts"),
                                   status=_status(p))
                for p in power.get("PowerSupplies", [])
            ],
            redundancy=[
                RedundancyReading(name=r.get("Name") or "Redundancy", mode=r.get("Mode"), status=_status(r))
                for r in [*thermal.get("Redundancy", []), *power.get("Redundancy", [])]
            ],
        )
