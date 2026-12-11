"""Adaptive server polling.

Servers are polled every NORMAL_INTERVAL seconds. A fault is only believed
once it has been seen on CONFIRM_POLLS consecutive polls, so while a fault is
*pending* (or a confirmed one is waiting to clear) the server is polled every
FAST_INTERVAL seconds to settle the question quickly. A fault that disappears
while pending was a blink: nothing is raised and polling goes back to normal.

After the state last changed the server stays fast for SETTLE_SECONDS, then
calms down. Persisting faults do not extend this. Only power supply and
redundancy faults speed up the rest of the rack; a single fan only speeds up
its own server.
"""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session

import notifications
from db import engine, get_servers_db
from errors import DeviceError
from faults import Faults, classify, is_rack_wide
from models import Server, Temperature
from redfish_api import get_server_snapshot
from thresholds import AlertRules, current_rules

log = logging.getLogger(__name__)

NORMAL_INTERVAL = 30.0
FAST_INTERVAL = 5.0
CONFIRM_POLLS = 3  # consecutive sightings before a fault is raised
CLEAR_POLLS = 2  # consecutive misses before a raised fault is resolved
SERVER_REFRESH_SECONDS = 10  # how often the server list is reloaded from the database
SETTLE_SECONDS = 15.0  # stay fast this long after the last change


@dataclass
class Observation:
    reachable: bool = True
    health: str = "OK"
    temperature: float | None = None
    faults: dict[str, str] = field(default_factory=dict)
    health_trusted: bool = True


def server_health_key(server: Server) -> str:
    return f"server_health:{server.name}:rack{server.rack}"


def observe(server: Server) -> Observation:
    try:
        snap = get_server_snapshot(server.ip)
    except DeviceError:
        return Observation(reachable=False, health="Unreachable")
    classified: Faults = classify(snap["thermal"], snap["power"])
    temp = None
    for t in snap["thermal"].get("Temperatures", []):
        if t.get("PhysicalContext") == "Intake":
            temp = t.get("ReadingCelsius")
    return Observation(
        health=snap["health"],
        temperature=temp,
        faults=classified.faults,
        health_trusted=not classified.has_unknown,
    )


@dataclass
class Tracker:
    serial: str
    rack: int
    last_poll: float = float("-inf")
    fast_until: float = 0.0
    seen: dict[str, int] = field(default_factory=dict)  # key -> consecutive sightings
    missed: dict[str, int] = field(default_factory=dict)  # confirmed key -> consecutive misses
    confirmed: set[str] = field(default_factory=set)

    @property
    def pending(self) -> bool:
        return any(k not in self.confirmed for k in self.seen) or bool(self.missed)


class Poller:
    def __init__(  # noqa: PLR0913 - injectable seams so tests can fake time, the BMC and notifications
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        observe_fn: Callable[[Server], Observation] = observe,
        record_fn: Callable[[Server, Observation], None] | None = None,
        send: Callable[[str, str], Any] | None = None,
        resolve: Callable[[str], Any] | None = None,
        rules_fn: Callable[[], AlertRules] = current_rules,
    ):
        self.rules_fn = rules_fn
        self.clock = clock
        self.observe_fn = observe_fn
        self.record_fn = record_fn or record
        self.send = send or (lambda key, msg: notifications.send_notification(key, msg))
        self.resolve = resolve or (lambda key: notifications.resolve_notification(key))
        self.trackers: dict[str, Tracker] = {}
        self.rack_fast_until: dict[int, float] = {}
        self.polls = 0

    def interval(self, t: Tracker, now: float) -> float:
        fast = (
            t.pending
            or now < t.fast_until
            or now < self.rack_fast_until.get(t.rack, 0.0)
        )
        return FAST_INTERVAL if fast else NORMAL_INTERVAL

    def due(self, servers: list[Server]) -> list[Server]:
        now = self.clock()
        due = []
        for s in servers:
            t = self.trackers.get(s.serial_number)
            if t is None or now - t.last_poll >= self.interval(t, now):
                due.append(s)
        return due

    def poll(self, server: Server, obs: Observation | None = None) -> None:
        now = self.clock()
        t = self.trackers.setdefault(
            server.serial_number, Tracker(server.serial_number, server.rack)
        )
        t.rack = server.rack
        t.last_poll = now
        self.polls += 1
        if obs is None:
            obs = self.observe_fn(server)
        self.record_fn(server, obs)
        self._apply(server, t, obs, now)

    def _bump(self, t: Tracker, key: str, now: float) -> None:
        t.fast_until = now + SETTLE_SECONDS
        if is_rack_wide(key):
            self.rack_fast_until[t.rack] = now + SETTLE_SECONDS

    def _notify_key(self, server: Server, key: str) -> str:
        if key in ("health", "unreachable"):
            return server_health_key(server)
        return f"server_fault:{server.serial_number}:{key}"

    def _present_faults(self, server: Server, t: Tracker, obs: Observation) -> tuple[dict[str, str], set[str]]:
        """Faults seen this poll, plus keys to leave untouched (no trustworthy reading)."""
        present = dict(obs.faults)
        if not obs.reachable:
            present["unreachable"] = (
                f"Server {server.name} with serialnumber {server.serial_number} "
                f"in rack {server.rack} is unreachable"
            )
        elif obs.health_trusted and obs.health != "OK":
            present["health"] = (
                f"Server health is not OK on server {server.name} with "
                f"serialnumber {server.serial_number} in rack {server.rack}"
            )
        # else: some sensor is offline, so the rollup health can't be believed;
        # the health key is left exactly as it was this poll.
        skip = {"health"} if obs.reachable and not obs.health_trusted else set()
        rules = self.rules_fn()
        if obs.temperature is None:
            skip.add("temperature")  # no reading: neither raise nor clear
        elif rules.temperature_enabled:
            limit = rules.threshold_for(server)
            above = obs.temperature > limit
            # Inside the clear band a raised alert is held, so a reading hovering at
            # the limit doesn't raise and resolve it over and over.
            held = "temperature" in t.confirmed and obs.temperature > limit - rules.temp_clear_margin
            if above or held:
                present["temperature"] = (
                    f"intake {obs.temperature:.1f} °C is above the {limit:g} °C limit"
                )
        # disabled: the key is simply absent, so a raised alert resolves
        return present, skip

    def _apply(self, server: Server, t: Tracker, obs: Observation, now: float) -> None:
        present, skip = self._present_faults(server, t, obs)

        for key, message in present.items():
            first = key not in t.seen
            t.seen[key] = t.seen.get(key, 0) + 1
            t.missed.pop(key, None)
            if first and is_rack_wide(key):
                self.rack_fast_until[t.rack] = now + SETTLE_SECONDS
            if key not in t.confirmed and t.seen[key] >= CONFIRM_POLLS:
                t.confirmed.add(key)
                if key not in ("health", "unreachable"):
                    message = f"{server.name} (rack {server.rack}): {message}"
                self.send(self._notify_key(server, key), message)
                self._bump(t, key, now)

        for key in list(t.seen):
            if key in present or key in skip:
                continue
            if key not in t.confirmed:
                del t.seen[key]  # blink: it went away before being confirmed
                continue
            t.missed[key] = t.missed.get(key, 0) + 1
            if t.missed[key] >= CLEAR_POLLS:
                t.confirmed.discard(key)
                del t.seen[key]
                del t.missed[key]
                self.resolve(self._notify_key(server, key))
                self._bump(t, key, now)
            else:
                self._bump(t, key, now)


def record(server: Server, obs: Observation) -> None:
    with Session(engine) as session:
        row = session.get(Server, server.serial_number)
        if row is None:
            return
        row.health = obs.health
        session.add(row)
        if obs.reachable:
            session.add(Temperature(server_serial=row.serial_number, value=obs.temperature))
        session.commit()


class PollerRunner:
    """Called every second by the scheduler: polls whichever servers are due."""

    def __init__(self, poller: Poller | None = None, workers: int = 16):
        self.poller = poller or Poller()
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self._servers: list[Server] = []
        self._loaded = float("-inf")

    def tick(self) -> int:
        now = time.monotonic()
        if now - self._loaded >= SERVER_REFRESH_SECONDS:
            with Session(engine) as session:
                servers = list(get_servers_db(session, 0, 1000))
                for s in servers:
                    session.expunge(s)
            self._servers = servers
            self._loaded = now
        due = self.poller.due(self._servers)
        for fut in [self.pool.submit(self._safe_poll, s) for s in due]:
            fut.result()
        return len(due)

    def _safe_poll(self, server: Server) -> None:
        try:
            self.poller.poll(server)
        except Exception:
            log.exception("polling %s failed", server.name)

    def shutdown(self) -> None:
        self.pool.shutdown(wait=False)
