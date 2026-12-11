#Datacenter

Small monitoring service for server racks. It polls servers through their BMCs
using Redfish. Collect temperatures from rack sensors and store them in database
to create temperature history. It warns when airflow looks to be blocked and
needs attention.

The service also has a dashboard with a rack view: every server is coloured by its
intake temperature and grouped by sensor zone. Selecting a server opens a side panel
with its temperature history, live Redfish readings (temperatures, fans, power
supplies, redundancy) and hardware details. Active alerts are listed above the rack;
health, fan, PSU, redundancy and airflow alerts resolve themselves on recovery.

Dashboard API (all under `/api`): `GET /temperatures/latest`,
`GET /servers/{id}/history?minutes=`, `GET /sensors/{id}/history?minutes=`
(1-1440, unknown ids give 404) and `GET /servers/{id}/sensors` (live readings,
fetched from the BMC on each call).

Alert rules are configurable on the Server configuration page. Every server and room
sensor alerts when its temperature goes above its own limit, or above the global default
(32 °C) when it has none. A limit can be set on the server/sensor page, or for many
devices at once on the config page; `PUT /api/servers/temp-threshold` and
`PUT /api/sensors/temp-threshold` take `{ids, threshold}` (null restores the default;
10-60 °C). `GET/PUT /api/settings` hold the default limit, the clear margin, the airflow rise (°C per
minute, default 3) and switches for the temperature and airflow alert types. Temperature
alerts are debounced like the other faults (3 readings to raise, 2 to clear) and resolve
themselves once the reading is `temp_clear_margin` (default 1 °C) below the limit, so a
reading hovering at the limit doesn't flap. Turning a type off resolves its alerts. Rules
are cached for up to 5 s in each process, so a change applies within a few seconds.
The same limit is drawn as the dashed line on the temperature graph.

The mockup servers copy and communicate via redfish while the Sensors use
their own API.

The airflow detector computes how much temperature has risen over
the last minute and if temperature have risen over 3.0 celsius and the other sensors 
that are above have not risen the detector will send notification that there is 
possible airflow blockage in the rack.

Tech stack is the following
Backend: Python, FastAPI, SQLModel and APScheduler.
Frontend: Vite, React and Typescript.
Database: PostgreSQL with the TimescaleDB extension (readings are a hypertable, 90 day retention)

Start the mockup datacenter
```bash
python3 mockup_servers/redfish_mockup.py --sensor-base-port 8081
```

Start the database (Postgres + TimescaleDB) and apply migrations. Migrations also
run automatically when the API or seed script starts. `DATABASE_URL` overrides the
default, see `.env.example`.
```bash
docker compose up -d db
uv sync
uv run alembic upgrade head
```

Seed the database with mockup units.
```bash
uv run seed.py
```

Start the api
```bash 
uv run fastapi dev main.py --port 8080
```

Create rack zones for each sensor.
```bash
curl -X POST http://127.0.0.1:8080/rack/create_zone/1
```

The API serves the built dashboard from `dashboard/dist` if it exists. Without
it the API still starts (a warning is logged) and only the API is available.
To serve the dashboard from the API, build it first:
```bash
cd dashboard
npm install
npm run build
```

Start the dashboard in development mode
```bash
cd dashboard
npm install
npm run dev
```

Dashboard checks (typecheck, lint, unit tests); see [docs/typescript-standard.md](docs/typescript-standard.md):
```bash
cd dashboard
npm run check
```
To start airflow blockage scenario.
```bash
curl -X POST http://127.0.0.1:8100/api/scenarios/rising-temperature/start \
  -H "Content-Type: application/json" \
  -d '{"servers": [1, 2, 3], "sensors": [1], "rate_c_per_min": 10, "max_rise_c": 50}'
```
To stop the scenario
```bash
curl -X POST http://127.0.0.1:8100/api/scenarios/rising-temperature/stop
```


## Adaptive polling

Servers are polled every 30 s (`poller.py`). A fault is only raised once it is
seen on 3 polls in a row; while it is unconfirmed the server is polled every 5 s,
and a fault that disappears in that time is treated as a blink: no alert, back
to 30 s. After the last change a server stays fast for 15 s, then calms down.
Persisting faults do not keep it fast.

- A fan sensor that is offline or has no reading is *unknown*, not broken. A fan
  counts as failed at 0 RPM or at/below its critical threshold while running.
  Lost fan/PSU redundancy is reported separately.
- Only power supply and redundancy faults speed up the rest of the rack; a single
  fan fault only speeds up its own server.
- The server's rollup health is ignored on polls where any sensor is offline.

`benchmarks/poll_benchmark.py` runs the poller against the mock BMCs
(200 servers: about 7.3 polls/s, vs about 33 before this change).

## Real BMCs (Dell iDRAC 9/10, HPE iLO 5/6)

The poller does not assume resource ids. It walks ServiceRoot -> Systems ->
`Links.Chassis` -> `Thermal`/`Power`, or `ThermalSubsystem`/`PowerSubsystem`
when that is all the BMC offers (iDRAC 10, newer iLO 6), so `System.Embedded.1`
(iDRAC) and `1` (iLO) both work. The layout is discovered once per server and
rediscovered if a resource goes missing (e.g. after a firmware update).

- **Addresses:** a server's `ip` may be `host`, `host:port` or `https://host`.
  Bare addresses use `BMC_SCHEME` (default `http`; use `https` for real BMCs).
- **TLS:** BMCs ship self-signed certificates, so certificates are not verified
  unless `BMC_CA_FILE` points to a CA bundle.
- **Auth:** one Redfish session (`X-Auth-Token`) per poll, logged out after, so
  BMCs with a small session limit are not exhausted. Falls back to basic auth
  if the BMC refuses to create a session. Use a read-only BMC account.
- **Quirks handled:** iLO fans are reported in percent without thresholds (a
  fan is faulty at 0 % or when the BMC marks it Critical); empty fan slots
  (`State: Absent`) are ignored; health uses `HealthRollup` with `Health` as
  fallback; `$expand` is used for collections when the BMC advertises it.
- **Slow BMCs:** raise `BMC_TIMEOUT` (default 10 s); iDRAC can take seconds
  per request.

Try the flavoured mocks with
`python3 mockup_servers/redfish_mockup.py --profile mixed` (or `idrac9`,
`idrac10`, `ilo5`, `ilo6`). They use the real ids, schemas and fan units, but
are still unauthenticated unless `--auth user:pass` is given. They are plain
HTTP; set `BMC_SCHEME=http`.

Not verified against physical hardware: the profiles are built from vendor and
DMTF documentation, so expect small differences on real firmware.
