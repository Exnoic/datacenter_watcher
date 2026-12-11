"""Login for the dashboard API: password users and server-side cookie sessions.

* Passwords are one-way hashed with scrypt (stdlib), per-user random salt.
* A login creates a random session token; only its SHA-256 is stored, the token itself
  lives in an HttpOnly, SameSite=Strict cookie (Secure over https). SameSite=Strict plus
  JSON-only mutations covers CSRF for a same-origin dashboard.
* Login attempts are rate limited in memory (per process): 5 per minute per (username, client IP),
  20 per minute per username overall, 30 per minute per client IP, and at most 4 scrypt
  hashes run at once. Attempts are reserved before hashing, so parallel guesses cannot
  slip past the limit. Behind a proxy, run uvicorn with --proxy-headers so the client IP is real.
* Every logged-in user is a full admin (there are no roles).
* The cookie is Secure unless COOKIE_SECURE=0 (local http development only).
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
from urllib.parse import urlsplit

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import Field
from sqlmodel import Session, col, select

import db
from api_models import StrictModel
from db import SessionDep
from models import AppUser, AuthSession

log = logging.getLogger(__name__)

COOKIE = "dcw_session"
SESSION_TTL = timedelta(hours=12)
MAX_FAILURES = 5  # per (username, ip) per window
MAX_PER_USER = 20  # per username across all IPs
MAX_PER_IP = 30
LOCKOUT_SECONDS = 60  # the rate-limit window
MAX_PARALLEL_HASHES = 4
MAX_TRACKED_NAMES = 256  # rate-limit map size that triggers pruning of expired entries
CLI_ARGC = 3  # auth.py set-password <username>
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "1").lower() not in ("0", "false", "no")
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

_hits: dict[tuple, list[float]] = {}
_hits_lock = threading.Lock()
_hash_slots = threading.BoundedSemaphore(MAX_PARALLEL_HASHES)


def _reserve(username: str, ip: str) -> bool:
    """Count this attempt now, before the slow hash, or refuse it. A successful login
    clears the (username, ip) count again, so only failures accumulate there."""
    now = time.monotonic()
    cutoff = now - LOCKOUT_SECONDS
    keys = [(("pair", username, ip), MAX_FAILURES), (("user", username), MAX_PER_USER),
            (("ip", ip), MAX_PER_IP)]
    with _hits_lock:
        if len(_hits) > MAX_TRACKED_NAMES:  # drop expired names so random usernames cannot grow the map forever
            for key in [k for k, v in _hits.items() if not v or v[-1] <= cutoff]:
                del _hits[key]
        recent = {}
        for key, limit in keys:
            recent[key] = [t for t in _hits.get(key, []) if t > cutoff]
            if len(recent[key]) >= limit:
                _hits[key] = recent[key]
                return False
        for key, _ in keys:
            _hits[key] = [*recent[key], now]
        return True


def _clear_failures(username: str, ip: str) -> None:
    with _hits_lock:
        _hits.pop(("pair", username, ip), None)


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


def same_origin(request: Request) -> None:
    """Refuse browser requests that come from another origin (CSRF, incl. sibling subdomains).
    Requests without an Origin header (curl, scripts) are not browser cross-site requests."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "Cross-origin request refused")


CurrentUser = Annotated[AppUser, Depends(current_user)]

router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(same_origin)])


class LoginRequest(StrictModel):
    username: Annotated[str, Field(min_length=1, max_length=128)]
    password: Annotated[str, Field(min_length=1, max_length=256)]


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, session: SessionDep):
    ip = request.client.host if request.client else "unknown"
    if not _reserve(body.username, ip):
        raise HTTPException(429, "Too many login attempts; try again in a minute",
                            headers={"Retry-After": str(LOCKOUT_SECONDS)})
    user = session.exec(select(AppUser).where(AppUser.username == body.username)).first()
    if not _hash_slots.acquire(timeout=5):
        raise HTTPException(503, "Server busy; try again", headers={"Retry-After": "5"})
    try:
        ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    finally:
        _hash_slots.release()
    if user is None or not ok:
        raise HTTPException(401, "Wrong username or password")
    _clear_failures(body.username, ip)
    for expired in session.exec(select(AuthSession).where(col(AuthSession.expires_at) < _now())).all():
        session.delete(expired)
    token = secrets.token_urlsafe(32)
    session.add(AuthSession(token_hash=_token_hash(token), user_id=user.id,
                            expires_at=_now() + SESSION_TTL))
    session.commit()
    response.set_cookie(COOKIE, token, max_age=int(SESSION_TTL.total_seconds()), httponly=True,
                        samesite="strict", secure=COOKIE_SECURE, path="/")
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
    if len(sys.argv) != CLI_ARGC or sys.argv[1] != "set-password":
        sys.exit("usage: python auth.py set-password <username>")
    new = getpass.getpass("New password: ")
    if new != getpass.getpass("Repeat: "):
        sys.exit("Passwords differ")
    with Session(db.engine) as s:
        set_password(s, sys.argv[2], new)
    print("Password set; existing sessions for this user are signed out.")  # noqa: T201 - CLI output
