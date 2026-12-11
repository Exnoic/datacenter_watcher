"""HTTP API for server configuration: credentials, AD templates, config jobs.

Passwords are write-only: no endpoint returns a stored or submitted password,
except /credentials/generate-password which returns a fresh random one.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

import auth
import config_jobs
import secrets_store
from api_models import StrictModel
from config_jobs import Login
from db import SessionDep
from models import AdTemplate, ConfigJob, Credential, Sensor, Server
from passwordgen import DEFAULT_LENGTH, MAX_LENGTH, MIN_LENGTH, generate_password
from redfish_config import Network, host_of, validate_network

router = APIRouter(
    prefix="/api", tags=["server-config"],
    dependencies=[Depends(auth.same_origin), Depends(auth.current_user)],
)

Role = Literal["Administrator", "Operator", "ReadOnly"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
# AD group names go into BMC payloads: no control characters
GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256,
                                             pattern=r"^[^\x00-\x1f\x7f]+$")]


class AdGroup(StrictModel):
    name: GroupName
    role: Role


def _unique_groups(groups: list[AdGroup]) -> list[AdGroup]:
    names = [g.name.lower() for g in groups]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate AD group names")
    return groups


# -- server search -------------------------------------------------------------

SEARCH_MAX_LIMIT = 100


def _like_pattern(q: str) -> str:
    """Contains-match pattern with the user's own % and _ taken literally."""
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/config/servers")
def search_servers(
    session: SessionDep,
    q: Annotated[str, Query(min_length=1, max_length=128)],
    limit: Annotated[int, Query(ge=1, le=SEARCH_MAX_LIMIT)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Servers whose name, IP or serial contains q (case-insensitive). Never lists without a query."""
    q = q.strip()
    if not q:
        raise HTTPException(422, "Search text must not be blank")
    pattern = _like_pattern(q)
    match = or_(*(col(c).ilike(pattern, escape="\\") for c in (Server.name, Server.ip, Server.serial_number)))
    rows = session.exec(select(Server).where(match).order_by(col(Server.name), col(Server.serial_number))
                        .offset(offset).limit(limit + 1)).all()
    return {
        "items": [{"serial_number": s.serial_number, "name": s.name, "ip": s.ip} for s in rows[:limit]],
        "has_more": len(rows) > limit,
    }


# -- credentials ---------------------------------------------------------------


class CredentialIn(StrictModel):
    name: Name
    username: Name
    password: Annotated[str, Field(min_length=1, max_length=128)]


class CredentialUpdate(StrictModel):
    name: Name | None = None
    username: Name | None = None
    password: Annotated[str, Field(min_length=1, max_length=128)] | None = None


def _credential_out(c: Credential) -> dict:
    return {"id": c.id, "name": c.name, "username": c.username, "created_at": c.created_at}


def _encrypt(password: str) -> str:
    try:
        return secrets_store.encrypt(password)
    except secrets_store.SecretsError as error:
        raise HTTPException(503, str(error)) from error


def _commit_unique(session, what: str) -> None:
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(409, f"A {what} with that name already exists") from error


@router.get("/credentials")
def list_credentials(session: SessionDep):
    rows = session.exec(select(Credential).order_by(col(Credential.name))).all()
    return [_credential_out(c) for c in rows]


@router.post("/credentials", status_code=201)
def create_credential(session: SessionDep, body: CredentialIn):
    credential = Credential(name=body.name, username=body.username,
                            password_enc=_encrypt(body.password))
    session.add(credential)
    _commit_unique(session, "credential")
    session.refresh(credential)
    return _credential_out(credential)


@router.put("/credentials/{credential_id}")
def update_credential(session: SessionDep, credential_id: int, body: CredentialUpdate):
    credential = session.get(Credential, credential_id)
    if credential is None:
        raise HTTPException(404, "Unknown credential")
    if body.name is not None:
        credential.name = body.name
    if body.username is not None:
        credential.username = body.username
    if body.password is not None:
        credential.password_enc = _encrypt(body.password)
    session.add(credential)
    _commit_unique(session, "credential")
    return _credential_out(credential)


@router.delete("/credentials/{credential_id}", status_code=204)
def delete_credential(session: SessionDep, credential_id: int):
    credential = session.get(Credential, credential_id)
    if credential is None:
        raise HTTPException(404, "Unknown credential")
    session.delete(credential)
    session.commit()
    return Response(status_code=204)


class GenerateRequest(StrictModel):
    length: Annotated[int, Field(ge=MIN_LENGTH, le=MAX_LENGTH)] = DEFAULT_LENGTH
    symbols: bool = True


@router.post("/credentials/generate-password")
def generate(body: GenerateRequest | None = None):
    body = body or GenerateRequest()
    return {"password": generate_password(body.length, body.symbols)}


# -- AD templates -----------------------------------------------------------------


class TemplateIn(StrictModel):
    name: Name
    groups: Annotated[list[AdGroup], Field(max_length=64)]

    @model_validator(mode="after")
    def _check(self):
        _unique_groups(self.groups)
        return self


def _template_out(t: AdTemplate) -> dict:
    return {"id": t.id, "name": t.name, "groups": t.groups}


@router.get("/ad-templates")
def list_templates(session: SessionDep):
    rows = session.exec(select(AdTemplate).order_by(col(AdTemplate.name))).all()
    return [_template_out(t) for t in rows]


@router.post("/ad-templates", status_code=201)
def create_template(session: SessionDep, body: TemplateIn):
    template = AdTemplate(name=body.name, groups=[g.model_dump() for g in body.groups])
    session.add(template)
    _commit_unique(session, "template")
    session.refresh(template)
    return _template_out(template)


@router.put("/ad-templates/{template_id}")
def update_template(session: SessionDep, template_id: int, body: TemplateIn):
    template = session.get(AdTemplate, template_id)
    if template is None:
        raise HTTPException(404, "Unknown template")
    template.name = body.name
    template.groups = [g.model_dump() for g in body.groups]
    session.add(template)
    _commit_unique(session, "template")
    return _template_out(template)


@router.delete("/ad-templates/{template_id}", status_code=204)
def delete_template(session: SessionDep, template_id: int):
    template = session.get(AdTemplate, template_id)
    if template is None:
        raise HTTPException(404, "Unknown template")
    session.delete(template)
    session.commit()
    return Response(status_code=204)


# -- jobs ---------------------------------------------------------------------------


class CredentialRef(StrictModel):
    credential_id: int


class CredentialLogin(StrictModel):
    username: Name
    password: Annotated[str, Field(min_length=1, max_length=128)]


class NetworkIn(StrictModel):
    ip: str
    netmask: str
    gateway: str


class JobRequest(StrictModel):
    server_serials: Annotated[list[str], Field(min_length=1, max_length=500)]
    credential: CredentialRef | CredentialLogin
    # None = leave AD mappings alone; [] = remove all mappings
    ad_groups: Annotated[list[AdGroup], Field(max_length=64)] | None = None
    ad_template_id: int | None = None
    network: NetworkIn | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.ad_groups is not None and self.ad_template_id is not None:
            raise ValueError("Give ad_groups or ad_template_id, not both")
        if self.ad_groups:
            _unique_groups(self.ad_groups)
        if self.network and len(self.server_serials) != 1:
            raise ValueError("A network change applies to exactly one server")
        if len(set(self.server_serials)) != len(self.server_serials):
            raise ValueError("Duplicate server serials")
        if self.ad_groups is None and self.ad_template_id is None and not self.network:
            raise ValueError("Nothing to configure: give ad_groups, ad_template_id or network")
        return self


def _server_names(session, jobs: list[ConfigJob]) -> dict[str, str]:
    serials = {j.server_serial for j in jobs}
    if not serials:
        return {}
    rows = session.exec(select(Server.serial_number, Server.name).where(col(Server.serial_number).in_(serials)))
    return dict(rows.all())


def _job_out(job: ConfigJob, names: dict[str, str]) -> dict:
    return {
        "id": job.id, "server_serial": job.server_serial,
        "server_name": names.get(job.server_serial, job.server_serial), "status": job.status,
        "steps": job.steps, "error": job.error, "created_at": job.created_at,
        "started_at": job.started_at, "finished_at": job.finished_at,
    }


def _ad_groups_for(session: Session, body: JobRequest) -> list[dict] | None:
    if body.ad_template_id is not None:
        template = session.get(AdTemplate, body.ad_template_id)
        if template is None:
            raise HTTPException(404, "Unknown template")
        return template.groups
    if body.ad_groups is not None:
        return [g.model_dump() for g in body.ad_groups]
    return None


def _checked_network(session: Session, body: JobRequest) -> dict:
    """Validate the requested network change; it may not collide with another device."""
    net = Network(**body.network.model_dump())
    try:
        validate_network(net)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    target = body.server_serials[0]
    others = [s.ip for s in session.exec(select(Server)) if s.serial_number != target]
    others += session.exec(select(Sensor.ip)).all()
    if any(host_of(ip) == net.ip for ip in others):
        raise HTTPException(409, f"{net.ip} is already used by another server or sensor")
    return body.network.model_dump()


def _login_for(session: Session, body: JobRequest) -> tuple[Login, int | None]:
    """The BMC login to use, and the stored credential id it came from (None for inline credentials)."""
    if not isinstance(body.credential, CredentialRef):
        return Login(body.credential.username, body.credential.password), None
    stored = session.get(Credential, body.credential.credential_id)
    if stored is None:
        raise HTTPException(404, "Unknown credential")
    try:
        login = Login(stored.username, secrets_store.decrypt(stored.password_enc))
    except secrets_store.SecretsError as error:
        raise HTTPException(503, str(error)) from error
    return login, stored.id


@router.post("/config-jobs", status_code=202)
def create_jobs(session: SessionDep, body: JobRequest):
    servers = {s.serial_number: s for s in session.exec(
        select(Server).where(col(Server.serial_number).in_(body.server_serials)))}
    missing = [s for s in body.server_serials if s not in servers]
    if missing:
        raise HTTPException(404, f"Unknown servers: {', '.join(missing)}")
    request: dict = {"ad_groups": _ad_groups_for(session, body)}
    if body.network:
        request["network"] = _checked_network(session, body)
    login, credential_id = _login_for(session, body)
    if credential_id is not None:
        request["credential_id"] = credential_id

    try:
        jobs = config_jobs.submit_all(session, body.server_serials, login, request)
    except config_jobs.Busy as error:
        raise HTTPException(409, f"Already being configured: {error}") from error
    names = _server_names(session, jobs)
    return {"jobs": [_job_out(j, names) for j in jobs]}


@router.get("/config-jobs")
def list_jobs(session: SessionDep, limit: Annotated[int, Query(ge=1, le=500)] = 100):
    rows = session.exec(
        select(ConfigJob).order_by(col(ConfigJob.created_at).desc()).limit(limit)).all()
    names = _server_names(session, rows)
    return [_job_out(j, names) for j in rows]


@router.get("/config-jobs/{job_id}")
def get_job(session: SessionDep, job_id: str):
    job = session.get(ConfigJob, job_id)
    if job is None:
        raise HTTPException(404, "Unknown job")
    return _job_out(job, _server_names(session, [job]))
