import logging
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import col, select

import auth
import config_jobs
import db
from config_api import router as config_router
from db import SessionDep, create_db_and_tables, get_sensors_db, get_server_db_data, get_servers_db
from errors import AuthFailed, ConnectionFailed, DeviceError, NotFound, Timeout
from health_check import health_check_runner
from inventory import (
    PlacementError,
    SensorUpdate,
    ServerUpdate,
    SettingsUpdate,
    ThresholdUpdate,
    save_settings,
    set_temp_threshold,
    update_sensor,
    update_server,
)
from models import Notification, Sensor, Server
from notifications import is_auto_managed, resolve_notification
from poller import PollerRunner
from redfish_api import get_server_snapshot
from schemas import LiveSensors
from thresholds import MAX_MARGIN, MAX_RISE, MAX_THRESHOLD, MIN_MARGIN, MIN_RISE, MIN_THRESHOLD, load_rules

STATUS = {NotFound: 404, AuthFailed: 502, Timeout: 504, ConnectionFailed: 503}


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    auth.bootstrap_admin()
    config_jobs.start()
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        health_check_runner, "interval", seconds=30, max_instances=1, coalesce=True
    )
    runner = PollerRunner()
    scheduler.add_job(runner.tick, "interval", seconds=1, max_instances=1, coalesce=True)
    scheduler.start()
    yield
    scheduler.shutdown()
    runner.shutdown()
    config_jobs.stop()


# the interactive docs and schema describe every admin endpoint: only served to logged-in users
app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
api = APIRouter(prefix="/api", dependencies=[Depends(auth.same_origin), Depends(auth.current_user)])

@app.post("/rack/create_zone/{rack}",
          dependencies=[Depends(auth.same_origin), Depends(auth.current_user)])
async def create_zone(rack: int, session: SessionDep):
    return db.zone_creator_db(session, rack)

@api.get("/openapi.json", include_in_schema=False)
def openapi_schema():
    return app.openapi()

@api.get("/servers")
def get_all_servers(session: SessionDep):
    return get_servers_db(session)

@api.get("/sensors")
def get_all_sensors(session: SessionDep):
    return get_sensors_db(session)

@api.get("/temperatures/latest")
def latest_temperatures(session: SessionDep):
    """Newest reading per server (intake) and per standalone sensor, for the rack heat map."""
    return db.latest_temperatures_db(session)

Minutes = Annotated[int, Query(ge=1, le=db.MAX_HISTORY_MINUTES)]

@api.get("/servers/{server_id}/history")
def server_history(session: SessionDep, server_id: str, minutes: Minutes = 60):
    if get_server_db_data(server_id, session) is None:
        raise HTTPException(status_code=404, detail="Unknown server")
    return db.temperature_history_db(session, server_serial=server_id, minutes=minutes)

@api.get("/sensors/{sensor_id}/history")
def sensor_history(session: SessionDep, sensor_id: str, minutes: Minutes = 60):
    if session.get(Sensor, sensor_id) is None:
        raise HTTPException(status_code=404, detail="Unknown sensor")
    return db.temperature_history_db(session, sensor_id=sensor_id, minutes=minutes)

@api.get("/servers/{server_id}/sensors", response_model=LiveSensors)
def server_sensors(session: SessionDep, server_id: str):
    """Live Redfish readings for one server.

    Sync on purpose: FastAPI runs it in the threadpool, and a hung BMC only
    blocks one worker until the Redfish client's timeout.
    """
    server = get_server_db_data(server_id, session)
    if server is None:
        raise HTTPException(status_code=404, detail="Unknown server")
    return LiveSensors.from_snapshot(get_server_snapshot(server.ip, retries=1))

def _settings_out(session: SessionDep) -> dict:
    return {**asdict(load_rules(session)), "limits": {
        "temp_threshold": [MIN_THRESHOLD, MAX_THRESHOLD], "airflow_rise_delta": [MIN_RISE, MAX_RISE],
        "temp_clear_margin": [MIN_MARGIN, MAX_MARGIN]}}

@api.get("/settings")
def get_settings(session: SessionDep):
    return _settings_out(session)

@api.put("/settings")
def put_settings(session: SessionDep, update: SettingsUpdate):
    save_settings(session, update)
    return _settings_out(session)

def _set_thresholds(session: SessionDep, table, update: ThresholdUpdate):
    missing = set_temp_threshold(session, table, update)
    if missing:
        raise HTTPException(status_code=404, detail=f"Unknown device: {', '.join(missing[:5])}")
    return {"updated": len(set(update.ids))}

@api.put("/servers/temp-threshold")
def set_server_thresholds(session: SessionDep, update: ThresholdUpdate):
    return _set_thresholds(session, Server, update)

@api.put("/sensors/temp-threshold")
def set_sensor_thresholds(session: SessionDep, update: ThresholdUpdate):
    return _set_thresholds(session, Sensor, update)

@api.get("/servers/{server_id}")
def get_server_db(session: SessionDep, server_id: str):
    return get_server_db_data(server_id, session)

@api.patch("/servers/{server_id}")
def edit_server(session: SessionDep, server_id: str, update: ServerUpdate):
    try:
        server = update_server(session, server_id, update)
    except PlacementError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if server is None:
        raise HTTPException(status_code=404, detail="Unknown server")
    return server

@api.patch("/sensors/{sensor_id}")
def edit_sensor(session: SessionDep, sensor_id: str, update: SensorUpdate):
    sensor = update_sensor(session, sensor_id, update)
    if sensor is None:
        raise HTTPException(status_code=404, detail="Unknown sensor")
    return sensor

@api.get("/notifications")
def active_alerts(session: SessionDep):
    return session.exec(
        select(Notification)
        .where(col(Notification.resolved_at).is_(None))
        .order_by(col(Notification.created_at).desc())
    ).all()

@api.put("/notification/{key}/resolve")
def resolve_notify(session: SessionDep, key: str):
    active = session.exec(
        select(Notification)
        .where(col(Notification.key) == key)
        .where(col(Notification.resolved_at).is_(None))
    ).first()
    if active is not None and is_auto_managed(active.kind):
        raise HTTPException(
            status_code=409,
            detail="This alert clears itself when the fault is gone",
        )
    return resolve_notification(key)


@app.exception_handler(DeviceError)
def device_error_handler(request: Request, exc: DeviceError):
    status = STATUS.get(type(exc), 502)
    return JSONResponse(
        status_code=status, content={"error": type(exc).__name__, "detail": str(exc)}
    )

app.include_router(auth.router)
app.include_router(api)
app.include_router(config_router)
DASHBOARD_DIST = Path(__file__).parent / "dashboard" / "dist"
if DASHBOARD_DIST.is_dir():
    app.mount("/", StaticFiles(directory=DASHBOARD_DIST, html=True), name="dashboard")
else:
    logging.getLogger("uvicorn.error").warning(
        "dashboard/dist not found; serving API only. "
        "Run `npm run build` in dashboard/ to serve the dashboard."
    )
