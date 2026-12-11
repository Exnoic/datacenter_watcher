# Server configuration API

Push AD group role mappings and a static management IP to iDRAC / iLO BMCs.

## Setup

BMC passwords must be sent to the BMC, so they are **encrypted** (Fernet), not one-way hashed.
Set a key before using the credential store; without it, storing or loading a credential fails (503):

    export CREDENTIAL_KEY=$(python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")

Losing the key makes stored passwords unreadable. Run `alembic upgrade head` (done on startup).

## Endpoints (all under `/api`)

| Method + path | Purpose |
|---|---|
| `GET/POST /credentials`, `PUT/DELETE /credentials/{id}` | `{name, username, password}`; the password is write-only and never returned |
| `POST /credentials/generate-password` | `{length?: 12-39 (default 20), symbols?: true}` -> `{password}` (NIST SP 800-63B style: CSPRNG, long; 39 is the smallest BMC maximum, Dell 4-40 / iLO 8-39) |
| `GET/POST /ad-templates`, `PUT/DELETE /ad-templates/{id}` | `{name, groups: [{name, role}]}`, role = `Administrator` / `Operator` / `ReadOnly` |
| `POST /config-jobs` | `{server_serials[], credential: {credential_id} or {username, password}, ad_groups? or ad_template_id?, network?: {ip, netmask, gateway}}` -> 202 `{jobs: [Job]}`, one job per server. `network` needs exactly one server |
| `GET /config-jobs`, `GET /config-jobs/{id}` | `Job = {id, server_serial, status: queued/running/succeeded/failed, steps: [{name, status: pending/running/succeeded/failed, error}], error, created_at, started_at, finished_at}` |

Steps: `connect`, `access_groups` (if groups given), `network` + `verify` (if network given).

## Behaviour

* Exactly 10 worker threads; further jobs wait in a FIFO queue and start as workers free up.
* A server with a queued/running job cannot get another (409).
* Job passwords live in memory only. A restart fails queued/running jobs ("Interrupted by a restart").
* IP change: after the PATCH the old address goes dark, so `verify` logs in at the new address
  (same port/scheme) and checks the reported ip/netmask/gateway. Only after that does the `server.ip` row change.
  If verification fails the job fails and `server.ip` keeps the old value, so check the BMC console.
* Only group->role mappings are written. Directory settings (domain controllers, enabling AD) are not touched.
* Vendor paths: Dell `Managers/<id>/Attributes` (`ADGroup.N.*`, `IPv4.1.*` on iDRAC9, standard
  EthernetInterface on iDRAC10); HPE `AccountService.ActiveDirectory.RemoteRoleMapping` (max 6) and
  `EthernetInterfaces/1`. Dell allows 5 groups.

## Security

* **Login is required for the whole API** (`/api/*` and `/rack/create_zone`) except `/api/auth/login`.
  Passwords are scrypt-hashed; sessions are server-side, in an HttpOnly + SameSite=Strict cookie (Secure over https).
  `POST /api/auth/login {username, password}` -> 200 `{username}` (401 wrong login, 429 + `Retry-After` after 5
  failures in a minute), `POST /api/auth/logout` -> 204, `GET /api/auth/me` -> `{username}` or 401.
  Sessions last 12 h. Every logged-in user is a full admin: there are no roles, so do not hand out
  "read-only" logins.
* Login attempts are limited per process: 5 failures/min per (username, IP), 20/min per username, 30/min per IP,
  4 concurrent password hashes. Run uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy>` behind a proxy
  or every client looks like the proxy. The proxy must also pass the original `Host` header
  (nginx: `proxy_set_header Host $host;`), because the Origin check compares it with the browser's `Origin`; otherwise every browser write gets 403.
* The cookie is `Secure` unless `COOKIE_SECURE=0` (plain-http local development only); behind a TLS proxy keep it on.
* CSRF: SameSite=Strict, plus mutating requests carrying an `Origin` header for another host get 403.
* `/docs`, `/redoc` and `/openapi.json` are off; the schema is at `/api/openapi.json` for logged-in users.
* First user: set `ADMIN_PASSWORD` (>= 12 chars, and optionally `ADMIN_USERNAME`, default `admin`) before the first
  start; it is only used while no user exists, then remove it. Later: `python auth.py set-password <username>`
  (creates or resets the user and signs it out everywhere).
* Configuration writes require `https://` and session auth (no basic-auth fallback). `CONFIG_ALLOW_INSECURE=1`
  lifts both for lab/mock BMCs. Set `BMC_CA_FILE` to verify BMC certificates; without it a warning is logged
  and certificates are not verified.
* `ad_groups` omitted = leave mappings alone; `ad_groups: []` = remove all mappings.
* Dell group entries are written without `ADGroup.N.Domain`; set the domain on the BMC if lookups need it.
* A dropped connection during the IP change is not an error by itself: `verify` decides. iLO is reset
  (`Manager.Reset`) when it answers `ResetRequired`.
* At most one queued/running job per server (lock + partial unique index `uq_config_job_active_server`).
