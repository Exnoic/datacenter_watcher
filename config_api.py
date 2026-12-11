"""HTTP API for server configuration: credentials, AD templates, config jobs.

Passwords are write-only: no endpoint returns a stored or submitted password,
except /credentials/generate-password which returns a fresh random one.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select

import auth
import config_jobs
import secrets_store
from redfish_config import Network, host_of, validate_network
from config_jobs import Login
from db import SessionDep
from models import AdTemplate, ConfigJob, Credential, Sensor, Server
from passwordgen import DEFAULT_LENGTH, MAX_LENGTH, MIN_LENGTH, generate_password

router = APIRouter(prefix="/api", tags=["server-config"], dependencies=[Depends(auth.same_origin), Depends(auth.current_user)])

Role = Literal["Administrator", "Operator", "ReadOnly"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
# AD group names go into BMC payloads: no control characters
GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256,
                                             pattern=r"^[^\x00-\x1f\x7f]+$")]


class AdGroup(BaseModel):
    name: GroupName
    role: Role


def _unique_groups(groups: list[AdGroup]) -> list[AdGroup]:
    names = [g.name.lower() for g in groups]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate AD group names")
    return groups


# -- credentials ---------------------------------------------------------------


class CredentialIn(BaseModel):
    name: Name
    username: Name
    password: Annotated[str, Field(min_length=1, max_length=128)]


class CredentialUpdate(BaseModel):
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


class GenerateRequest(BaseModel):
    length: Annotated[int, Field(ge=MIN_LENGTH, le=MAX_LENGTH)] = DEFAULT_LENGTH
    symbols: bool = True


@router.post("/credentials/generate-password")
def generate(body: GenerateRequest | None = None):
    body = body or GenerateRequest()
    return {"password": generate_password(body.length, body.symbols)}


# -- AD templates -----------------------------------------------------------------


class TemplateIn(BaseModel):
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


class CredentialRef(BaseModel):
    credential_id: int


class CredentialLogin(BaseModel):
    username: Name
    password: Annotated[str, Field(min_length=1, max_length=128)]


class NetworkIn(BaseModel):
    ip: str
    netmask: str
    gateway: str


class JobRequest(BaseModel):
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


def _job_out(job: ConfigJob) -> dict:
    return {
        "id": job.id, "server_serial": job.server_serial, "status": job.status,
        "steps": job.steps, "error": job.error, "created_at": job.created_at,
        "started_at": job.started_at, "finished_at": job.finished_at,
    }


@router.post("/config-jobs", status_code=202)
def create_jobs(session: SessionDep, body: JobRequest):
    servers = {s.serial_number: s for s in session.exec(
        select(Server).where(col(Server.serial_number).in_(body.server_serials)))}
    missing = [s for s in body.server_serials if s not in servers]
    if missing:
        raise HTTPException(404, f"Unknown servers: {', '.join(missing)}")
    request: dict = {"ad_groups": None}
    if body.ad_template_id is not None:
        template = session.get(AdTemplate, body.ad_template_id)
        if template is None:
            raise HTTPException(404, "Unknown template")
        request["ad_groups"] = template.groups
    elif body.ad_groups is not None:
        request["ad_groups"] = [g.model_dump() for g in body.ad_groups]

    if body.network:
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
        request["network"] = body.network.model_dump()

    if isinstance(body.credential, CredentialRef):
        stored = session.get(Credential, body.credential.credential_id)
        if stored is None:
            raise HTTPException(404, "Unknown credential")
        try:
            login = Login(stored.username, secrets_store.decrypt(stored.password_enc))
        except secrets_store.SecretsError as error:
            raise HTTPException(503, str(error)) from error
        request["credential_id"] = stored.id
    else:
        login = Login(body.credential.username, body.credential.password)

    try:
        jobs = config_jobs.submit_all(session, body.server_serials, login, request)
    except config_jobs.Busy as error:
        raise HTTPException(409, f"Already being configured: {error}") from error
    return {"jobs": [_job_out(j) for j in jobs]}


@router.get("/config-jobs")
def list_jobs(session: SessionDep, limit: Annotated[int, Query(ge=1, le=500)] = 100):
    rows = session.exec(
        select(ConfigJob).order_by(col(ConfigJob.created_at).desc()).limit(limit)).all()
    return [_job_out(j) for j in rows]


@router.get("/config-jobs/{job_id}")
def get_job(session: SessionDep, job_id: str):
    job = session.get(ConfigJob, job_id)
    if job is None:
        raise HTTPException(404, "Unknown job")
    return _job_out(job)
