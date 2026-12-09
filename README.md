#Datacenter

Small monitoring service for server racks. It polls servers through their BMCs
using Redfish. Collect temperatures from rack sensors and store them in database
to create temperature history. It warns when airflow looks to be blocked and
needs attention.

The service also has a simple dashboard dashboard where you can see notifications, Servers
and sensors.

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
