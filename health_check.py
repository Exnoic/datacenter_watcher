from datetime import UTC, datetime, timedelta

from sqlmodel import Session, col, select

from db import SessionDep, engine, get_sensors_db
from errors import DeviceError, DeviceOffline
from models import Sensor, Server, Temperature
from notifications import resolve_notification, send_notification
from sensor_api import get_sensor_temp
from thresholds import AlertRules, load_rules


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

    if len(readings) < 2:
        return None

    first, last = readings[0].value, readings[-1].value
    assert first is not None and last is not None  # filtered by the query
    return last - first


def airflow_key(sensor: Sensor) -> str:
    return f"airflow:sensor{sensor.sensor_id}:rack{sensor.rack}"


def temperature_key(sensor: Sensor) -> str:
    return f"temperature:sensor{sensor.sensor_id}"


def sensor_temperature_alerts(session: Session, sensors: list[Sensor], rules: AlertRules):
    """Raise/resolve the high-air-temperature alert of each polled sensor.
    An offline sensor (no reading) leaves its alert as it was."""
    for sensor in sensors:
        key = temperature_key(sensor)
        if not rules.temperature_enabled:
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
            send_notification(
                key=key,
                message=(f"Sensor {sensor.sensor_id} (rack {sensor.rack}, zone {sensor.zone}) reads "
                         f"{latest.value:.1f} °C, above the {limit:g} °C limit"),
            )
        else:
            resolve_notification(key)


def air_flow_blocked(sensors: list[Sensor], rules: AlertRules | None = None):
    STABLE_THRESHOLD = 1.0

    posible_blockage = False
    with Session(engine) as session:
        rules = rules or load_rules(session)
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
                        f"Possible airflow blockage in rack {sensor.rack}, zone {sensor.zone} (sensor {sensor.sensor_id}): "
                        f"+{a_sensor_rise:.1f} °C while the zones above are stable"
                    ),
                )
            else:
                resolve_notification(key)
