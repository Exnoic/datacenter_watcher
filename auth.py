"""Login for the dashboard API: password users and server-side cookie sessions.

* Passwords are one-way hashed with scrypt (stdlib), per-user random salt.
* A login creates a random session token; only its SHA-256 is stored, the token itself
  lives in an HttpOnly, SameSite=Strict cookie (Secure over https). SameSite=Strict plus
  JSON-only mutations covers CSRF for a same-origin dashboard.
* Repeated failures lock a username out for a minute (in memory, per process).
* The first user is created at startup from ADMIN_USERNAME (default "admin") and
  ADMIN_PASSWORD when no user exists yet. Add or reset users later with
  `python auth.py set-password <username>`.
"""

import getpass
import hashlib
import hmac
import logging
import os
import secrets
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

import db
from db import SessionDep
from models import AppUser, AuthSession

log = logging.getLogger(__name__)

COOKIE = "dcw_session"
SESSION_TTL = timedelta(hours=12)
MAX_FAILURES = 5
LOCKOUT_SECONDS = 60
MIN_PASSWORD_LENGTH = 12
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), dklen=32, **_SCRYPT)
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except ValueError:
        return False


# A real hash to compare against for unknown users, so timing does not reveal who exists.
_DUMMY_HASH = hash_password(secrets.token_hex(16))

_failures: dict[str, list[float]] = {}
_failures_lock = threading.Lock()


def _locked(username: str) -> bool:
    cutoff = time.monotonic() - LOCKOUT_SECONDS
    with _failures_lock:
        recent = [t for t in _failures.get(username, []) if t > cutoff]
        _failures[username] = recent
        return len(recent) >= MAX_FAILURES


def _record_failure(username: str) -> None:
    with _failures_lock:
        _failures.setdefault(username, []).append(time.monotonic())


def _clear_failures(username: str) -> None:
    with _failures_lock:
        _failures.pop(username, None)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def set_password(session: Session, username: str, password: str) -> AppUser:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    user = session.exec(select(AppUser).where(AppUser.username == username)).first()
    if user is None:
        user = AppUser(username=username, password_hash=hash_password(password))
    else:
        user.password_hash = hash_password(password)
        for old in session.exec(select(AuthSession).where(AuthSession.user_id == user.id)).all():
            session.delete(old)  # a new password signs everyone out
    session.add(user)
    session.commit()
    return user


def bootstrap_admin() -> None:
    """Create the first user from ADMIN_PASSWORD when the table is empty."""
    with Session(db.engine) as session:
        if session.exec(select(AppUser)).first() is not None:
            return
        password = os.environ.get("ADMIN_PASSWORD")
        if not password:
            log.error("No dashboard users exist and ADMIN_PASSWORD is not set: nobody can log in. "
                      "Set ADMIN_PASSWORD (and optionally ADMIN_USERNAME) and restart.")
            return
        try:
            set_password(session, os.environ.get("ADMIN_USERNAME", "admin"), password)
        except ValueError as error:
            log.error("Cannot create the first user: %s", error)
            return
        log.warning("Created the first dashboard user from ADMIN_USERNAME/ADMIN_PASSWORD; "
                    "remove ADMIN_PASSWORD from the environment.")


def current_user(session: SessionDep, token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    if token:
        auth = session.get(AuthSession, _token_hash(token))
        if auth is not None:
            expires = auth.expires_at
            if expires.tzinfo is None:  # SQLite drops the zone; Postgres keeps it
                expires = expires.replace(tzinfo=UTC)
            if expires > _now():
                user = session.get(AppUser, auth.user_id)
                if user is not None:
                    return user
            else:
                session.delete(auth)
                session.commit()
    raise HTTPException(401, "Not authenticated")


CurrentUser = Annotated[AppUser, Depends(current_user)]

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: Annotated[str, Field(min_length=1, max_length=128)]
    password: Annotated[str, Field(min_length=1, max_length=256)]


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, session: SessionDep):
    if _locked(body.username):
        raise HTTPException(429, "Too many failed logins; try again in a minute",
                            headers={"Retry-After": str(LOCKOUT_SECONDS)})
    user = session.exec(select(AppUser).where(AppUser.username == body.username)).first()
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not ok:
        _record_failure(body.username)
        raise HTTPException(401, "Wrong username or password")
    _clear_failures(body.username)
    for expired in session.exec(select(AuthSession).where(col(AuthSession.expires_at) < _now())).all():
        session.delete(expired)
    token = secrets.token_urlsafe(32)
    session.add(AuthSession(token_hash=_token_hash(token), user_id=user.id,
                            expires_at=_now() + SESSION_TTL))
    session.commit()
    response.set_cookie(COOKIE, token, max_age=int(SESSION_TTL.total_seconds()), httponly=True,
                        samesite="strict", secure=request.url.scheme == "https", path="/")
    return {"username": user.username}


@router.post("/logout", status_code=204)
def logout(session: SessionDep, token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    if token:
        auth = session.get(AuthSession, _token_hash(token))
        if auth is not None:
            session.delete(auth)
            session.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/")
    return response


@router.get("/me")
def me(user: CurrentUser):
    return {"username": user.username}


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "set-password":
        sys.exit("usage: python auth.py set-password <username>")
    new = getpass.getpass("New password: ")
    if new != getpass.getpass("Repeat: "):
        sys.exit("Passwords differ")
    with Session(db.engine) as s:
        set_password(s, sys.argv[2], new)
    print("Password set; existing sessions for this user are signed out.")
