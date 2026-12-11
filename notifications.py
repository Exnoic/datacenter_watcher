from datetime import UTC, datetime

from sqlmodel import Session, col, select

from db import engine
from models import Notification


# kind -> severity. Every kind is raised and resolved by the poller / health
# check, so none of them can be resolved by hand.
SEVERITY = {
    "psu": "critical",
    "redundancy": "critical",
    "health": "critical",
    "fan": "warning",
    "airflow": "warning",
    "temperature": "warning",
}


def classify_key(key: str) -> tuple[str, str]:
    """Derive (kind, severity) from a notification key."""
    if key.startswith("server_fault:"):
        kind = key.split(":", 2)[2].split(":", 1)[0]  # server_fault:<serial>:<kind>:<name>
    elif key.startswith("server_health:"):
        kind = "health"  # also covers unreachable servers
    else:
        kind = key.split(":", 1)[0]
    return kind, SEVERITY.get(kind, "warning")


def is_auto_managed(kind: str) -> bool:
    return kind in SEVERITY


def send_notification(key: str, message: str, kind: str | None = None):
    with Session(engine) as session:
        if _active(session, key) is not None:
            return False

        k, severity = classify_key(key)
        kind = kind or k
        severity = SEVERITY.get(kind, severity)
        session.add(Notification(key=key, message=message, kind=kind, severity=severity))
        session.commit()

    return True

def _active(session: Session, key: str) -> Notification | None:
    return session.exec(
        select(Notification)
        .where(col(Notification.key) == key)
        .where(col(Notification.resolved_at).is_(None))
    ).first()


def resolve_notification(key: str):
    with Session(engine) as session:
        active = _active(session, key)
        if active is None:
            return False

        active.resolved_at = datetime.now(UTC)
        session.add(active)
        session.commit()

    return True
