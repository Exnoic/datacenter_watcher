"""Alert rules: the global settings row plus each device's own temperature limit."""

import time
from dataclasses import dataclass

from sqlmodel import Session

from db import engine
from models import AlertSettings, Sensor, Server

MIN_THRESHOLD = 10.0
MAX_THRESHOLD = 60.0
MIN_MARGIN = 0.0
MAX_MARGIN = 10.0
MIN_RISE = 0.5
MAX_RISE = 20.0
CACHE_SECONDS = 5.0


@dataclass(frozen=True)
class AlertRules:
    default_temp_threshold: float = 32.0  # ASHRAE A1 allowable intake limit
    temperature_enabled: bool = True
    airflow_enabled: bool = True
    airflow_rise_delta: float = 3.0
    temp_clear_margin: float = 1.0

    def threshold_for(self, device: Server | Sensor) -> float:
        own = device.temp_threshold
        return self.default_temp_threshold if own is None else own


def load_rules(session: Session) -> AlertRules:
    row = session.get(AlertSettings, 1)
    if row is None:
        return AlertRules()
    return AlertRules(row.default_temp_threshold, row.temperature_enabled,
                      row.airflow_enabled, row.airflow_rise_delta, row.temp_clear_margin)


_cache: tuple[float, AlertRules] | None = None


def current_rules() -> AlertRules:
    """Rules for the polling loops: re-read at most every few seconds."""
    global _cache
    now = time.monotonic()
    if _cache is None or now - _cache[0] >= CACHE_SECONDS:
        with Session(engine) as session:
            _cache = (now, load_rules(session))
    return _cache[1]


def invalidate_cache() -> None:
    global _cache
    _cache = None
