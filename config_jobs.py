"""Server configuration jobs: one job per server, run by a fixed pool of workers.

A ThreadPoolExecutor with exactly WORKERS threads runs the jobs; further jobs wait
in its FIFO queue and start as soon as a worker frees up. Job state lives in the
`config_job` table. The BMC password is kept only in memory (`_secrets`) until the
job finishes, so a restart fails queued/running jobs ("interrupted") instead of
resuming them.
"""

import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

import db
import secrets_store
from redfish_config import BmcConfig, ChangeDropped, Network, verify_network, with_port
from errors import DeviceError
from models import ConfigJob, Credential, Server

log = logging.getLogger(__name__)

WORKERS = 10
VERIFY_TIMEOUT = 60.0

ACTIVE = ("queued", "running")


@dataclass(frozen=True)
class Login:
    username: str
    password: str

    def __repr__(self) -> str:  # keep the password out of logs and tracebacks
        return f"Login(username={self.username!r}, password=***)"


_pool: ThreadPoolExecutor | None = None
_secrets: dict[str, Login] = {}
_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(UTC)


def start() -> None:
    """Start the worker pool and fail jobs a previous process left unfinished."""
    global _pool
    with Session(db.engine) as session:
        for job in session.exec(select(ConfigJob).where(col(ConfigJob.status).in_(ACTIVE))):
            job.status = "failed"
            job.error = "Interrupted by a restart"
            job.finished_at = _now()
            session.add(job)
        session.commit()
        stored = session.exec(select(Credential)).first()
        if stored is not None:
            try:
                secrets_store.decrypt(stored.password_enc)
            except secrets_store.SecretsError as error:
                log.error("Stored BMC credentials are unusable: %s", error)
    _pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="config-worker")


def stop(wait: bool = False) -> None:
    """Drop queued jobs; with wait=True also block until running ones finish."""
    global _pool
    if _pool is not None:
        _pool.shutdown(wait=wait, cancel_futures=True)
        _pool = None


def plan_steps(request: dict[str, Any]) -> list[dict[str, Any]]:
    names = ["connect"]
    if request.get("ad_groups") is not None:  # [] means "clear all mappings"
        names.append("access_groups")
    if request.get("network"):
        names += ["network", "verify"]
    return [{"name": n, "status": "pending", "error": None} for n in names]


class Busy(Exception):
    def __init__(self, serials: list[str]):
        super().__init__(", ".join(serials))
        self.serials = serials


def submit_all(session: Session, serials: list[str], login: Login,
               request: dict[str, Any]) -> list[ConfigJob]:
    """Create one queued job per server and hand them to the pool, all or nothing.

    The busy check and the inserts happen under one lock (and the partial unique index
    from migration 0005 backs it up across processes), so two concurrent requests
    cannot both configure the same BMC.
    """
    if _pool is None:
        raise RuntimeError("config workers are not running")
    with _lock:
        busy = busy_servers(session, serials)
        if busy:
            raise Busy(busy)
        jobs = [ConfigJob(id=uuid.uuid4().hex, server_serial=serial, status="queued",
                          request=request, steps=plan_steps(request)) for serial in serials]
        session.add_all(jobs)
        try:
            session.commit()
        except IntegrityError as error:  # another process won the race
            session.rollback()
            raise Busy(serials) from error
        for job in jobs:
            _secrets[job.id] = login
    for job in jobs:
        session.refresh(job)
        _pool.submit(_run, job.id)
    return jobs


def busy_servers(session: Session, serials: list[str]) -> list[str]:
    """Serials that already have a queued or running job."""
    rows = session.exec(
        select(ConfigJob.server_serial)
        .where(col(ConfigJob.server_serial).in_(serials))
        .where(col(ConfigJob.status).in_(ACTIVE))
    ).all()
    return sorted(set(rows))


def _update(job_id: str, **changes: Any) -> None:
    with Session(db.engine) as session:
        job = session.get(ConfigJob, job_id)
        for key, value in changes.items():
            setattr(job, key, value)
        session.add(job)
        session.commit()


def _set_step(job_id: str, name: str, status: str, error: str | None = None) -> None:
    with Session(db.engine) as session:
        job = session.get(ConfigJob, job_id)
        # JSON columns are not mutation-tracked: assign a new list
        job.steps = [
            {**s, "status": status, "error": error} if s["name"] == name else s for s in job.steps
        ]
        session.add(job)
        session.commit()


class _StepFailed(Exception):
    pass


def _step(job_id: str, name: str, fn):
    _set_step(job_id, name, "running")
    try:
        result = fn()
    except (DeviceError, ValueError) as error:
        message = str(error) or type(error).__name__
        _set_step(job_id, name, "failed", message)
        raise _StepFailed(f"{name}: {message}") from error
    _set_step(job_id, name, "succeeded")
    return result


def _run(job_id: str) -> None:
    with _lock:
        login = _secrets.get(job_id)
    try:
        with Session(db.engine) as session:
            job = session.get(ConfigJob, job_id)
            server = session.get(Server, job.server_serial)
            request = dict(job.request)
            address = server.ip if server else None
        _update(job_id, status="running", started_at=_now())
        if address is None or login is None:
            raise _StepFailed("Server no longer exists" if address is None else "Missing login")
        _execute(job_id, address, login, request)
        _update(job_id, status="succeeded", finished_at=_now())
    except _StepFailed as error:
        _update(job_id, status="failed", error=str(error), finished_at=_now())
    except Exception as error:  # a worker must never die silently, the job must say why
        log.exception("config job %s crashed", job_id)
        _update(job_id, status="failed", error=f"Unexpected error: {type(error).__name__}",
                finished_at=_now())
    finally:
        with _lock:
            _secrets.pop(job_id, None)


def _apply_network(bmc: BmcConfig, net: Network) -> None:
    """A BMC that moves its own address often drops the connection mid-PATCH.
    That is not a failure: the verify step decides whether the change landed."""
    try:
        bmc.set_network(net)
    except ChangeDropped:
        log.info("connection dropped while changing %s; verifying at the new address", bmc.address)


def _execute(job_id: str, address: str, login: Login, request: dict[str, Any]) -> None:
    bmc = _step(job_id, "connect", lambda: BmcConfig(address, login.username, login.password))
    try:
        if request.get("ad_groups") is not None:
            _step(job_id, "access_groups", lambda: bmc.set_ad_groups(request["ad_groups"]))
        net_req = request.get("network")
        if not net_req:
            return
        net = Network(**net_req)
        _step(job_id, "network", lambda: _apply_network(bmc, net))
    finally:
        bmc.close()
    new_address = with_port(net.ip, address)
    _step(job_id, "verify", lambda: verify_network(
        new_address, login.username, login.password, net, timeout=VERIFY_TIMEOUT))
    with Session(db.engine) as session:  # only now is the new address known to work
        job = session.get(ConfigJob, job_id)
        server = session.get(Server, job.server_serial)
        server.ip = new_address
        session.add(server)
        session.commit()

