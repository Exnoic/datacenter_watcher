from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, col, select

from db import SessionDep, engine, get_sensors_db
from errors import DeviceError, DeviceOffline
from models import Sensor, Server, Temperature
from notifications import resolve_notification, send_notification
from sensor_api import get_sensor_temp
from thresholds import AlertRules, load_rules

MIN_READINGS_FOR_RISE = 2


def health_check_sensor(session: SessionDep):
    """Poll every sensor. Returns the sensors that were polled successfully
    (including offline ones); air_flow_blocked decides which alerts to raise
    and which to resolve."""
    polled_sensors = []

    for sensor in get_sensors_db(session, 0, 100):
        try:
            temp = get_sensor_temp(sensor.ip)
        except DeviceOffline:
            temp = None
        except DeviceError:
            continue

        session.add(Temperature(sensor_id=sensor.sensor_id, value=temp))
        polled_sensors.append(sensor)

    session.commit()
    return polled_sensors


def health_check_runner():
    """Poll the standalone sensors and check for airflow blockage.
    Servers are polled by poller.py."""
    with Session(engine) as session:
        sensors = health_check_sensor(session)

        if sensors:
            rules = load_rules(session)
            air_flow_blocked(sensors, rules)
            sensor_temperature_alerts(session, sensors, rules)


def rise_temp(session: Session, device: Server | Sensor, minutes: int = 1):
    time_span = datetime.now(UTC) - timedelta(minutes=minutes)

    match device:
        case Server():
            source = col(Temperature.server_serial) == device.serial_number
        case Sensor():
            source = col(Temperature.sensor_id) == device.sensor_id

    readings = session.exec(
        select(Temperature)
        .where(source)
        .where(col(Temperature.timestamp) >= time_span)
        .where(col(Temperature.value).is_not(None))
        .order_by(col(Temperature.timestamp))
    ).all()

    if len(readings) < MIN_READINGS_FOR_RISE:
        return None

    first, last = readings[0].value, readings[-1].value
    if first is None or last is None:  # excluded by the query; narrows the type
        return None
    return last - first


def airflow_key(sensor: Sensor) -> str:
    return f"airflow:sensor{sensor.sensor_id}:rack{sensor.rack}"


def temperature_key(sensor: Sensor) -> str:
    return f"temperature:sensor{sensor.sensor_id}"


CONFIRM_READINGS = 3  # consecutive readings above the limit before an alert is raised
CLEAR_READINGS = 2  # consecutive readings below the clear band before it is resolved


@dataclass
class TempState:
    above: int = 0
    below: int = 0


# Per process, like the poller's trackers: a restart just restarts the counting.
_temp_states: dict[str, TempState] = {}


def sensor_temperature_alerts(session: Session, sensors: list[Sensor], rules: AlertRules,
                              states: dict[str, TempState] | None = None):
    """Raise/resolve the high-air-temperature alert of each polled sensor.

    Debounced like server faults, and a raised alert is only resolved once the
    reading is `temp_clear_margin` below the limit. A reading inside that band
    holds the alert as it is. An offline sensor (no reading) changes nothing."""
    states = _temp_states if states is None else states
    for sensor in sensors:
        key = temperature_key(sensor)
        state = states.setdefault(sensor.sensor_id, TempState())
        if not rules.temperature_enabled:
            states.pop(sensor.sensor_id, None)
            resolve_notification(key)
            continue
        latest = session.exec(
            select(Temperature).where(col(Temperature.sensor_id) == sensor.sensor_id)
            .order_by(col(Temperature.timestamp).desc()).limit(1)
        ).first()
        if latest is None or latest.value is None:
            continue
        limit = rules.threshold_for(sensor)
        if latest.value > limit:
            state.above += 1
            state.below = 0
            if state.above >= CONFIRM_READINGS:
                send_notification(
                    key=key,
                    message=(f"Sensor {sensor.sensor_id} (rack {sensor.rack}, zone {sensor.zone}) reads "
                             f"{latest.value:.1f} °C, above the {limit:g} °C limit"),
                )
        elif latest.value <= limit - rules.temp_clear_margin:
            state.below += 1
            state.above = 0
            if state.below >= CLEAR_READINGS:
                resolve_notification(key)
        else:  # in the clear band: neither a new rise nor a recovery
            state.above = 0
            state.below = 0


def air_flow_blocked(sensors: list[Sensor], rules: AlertRules):
    STABLE_THRESHOLD = 1.0

    posible_blockage = False
    with Session(engine) as session:
        for sensor in sensors:
            key = airflow_key(sensor)
            a_sensor_rise = rise_temp(session, sensor)
            if (not rules.airflow_enabled or a_sensor_rise is None
                    or a_sensor_rise < rules.airflow_rise_delta):
                resolve_notification(key)
                continue

            sensors_above = session.exec(
                select(Sensor)
                .where(col(Sensor.rack) == sensor.rack)
                .where(col(Sensor.zone) > sensor.zone)
                .order_by(col(Sensor.zone))
            ).all()

            above_rises = [rise_temp(session, s) for s in sensors_above]
            above_rises = [r for r in above_rises if r is not None]

            posible_blockage = bool(above_rises) and all(
                b_sensor_rise < STABLE_THRESHOLD for b_sensor_rise in above_rises
            )


            if posible_blockage is True:
                send_notification(
                    key=key,
                    message=(
                        f"Possible airflow blockage in rack {sensor.rack}, zone {sensor.zone} "
                        f"(sensor {sensor.sensor_id}): "
                        f"+{a_sensor_rise:.1f} °C while the zones above are stable"
                    ),
                )
            else:
                resolve_notification(key)
