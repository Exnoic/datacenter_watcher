import { useEffect, useState } from "react";
import { formatTemp, heatColor } from "../heat";
import { EditForm } from "./EditForm";
import type { HistoryPoint, LiveSensors, Server, Status } from "./types";

const REFRESH_MS = 10000;

function tone(status?: Status): string {
  if (status?.State === "UnavailableOffline" || status?.State === "Absent") return "unknown";
  return (status?.Health ?? "unknown").toLowerCase();
}

export function ServerPanel({ server, onClose, onSaved }: { server: Server; onClose: () => void; onSaved: () => void }) {
  const [live, setLive] = useState<LiveSensors>();
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [error, setError] = useState<string>();
  const serial = server.serial_number;

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [sensorsRes, historyRes] = await Promise.all([
          fetch(`/api/servers/${serial}/sensors`),
          fetch(`/api/servers/${serial}/history?minutes=60`),
        ]);
        if (!sensorsRes.ok) {
          const body = await sensorsRes.json().catch(() => ({}));
          throw new Error(body.detail ?? body.error ?? `HTTP ${sensorsRes.status}`);
        }
        const [l, h] = [await sensorsRes.json(), historyRes.ok ? await historyRes.json() : []];
        if (cancelled) return;
        setLive(l);
        setHistory(h);
        setError(undefined);
      } catch (err) {
        if (!cancelled) setError((err as Error).message);
      }
    }
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [serial]);

  return (
    <aside className="panel" aria-label={`${server.name} details`}>
      <header>
        <div>
          <h2>{server.name}</h2>
          <p className="muted">{server.manufacturer} {server.model} · {server.ip}</p>
        </div>
        <button type="button" onClick={onClose} aria-label="Close panel">✕</button>
      </header>

      <EditForm
        url={`/api/servers/${serial}`}
        nameField="name"
        name={server.name}
        placement={server}
        onSaved={onSaved}
      />

      <Sparkline points={history} />

      {error && <p className="banner">Live readings unavailable: {error}</p>}
      {!live && !error && <p className="muted">Loading live readings…</p>}
      {live && (
        <>
          <Group title="Temperatures">
            {live.temperatures.map((t) => (
              <Row key={t.Name} name={t.Name} status={t.Status}
                value={formatTemp(t.ReadingCelsius)} color={t.PhysicalContext === "Intake" ? heatColor(t.ReadingCelsius) : undefined} />
            ))}
          </Group>
          <Group title="Fans">
            {live.fans.map((f) => (
              <Row key={f.Name} name={f.Name} status={f.Status}
                value={f.Reading == null ? "n/a" : `${f.Reading} ${f.ReadingUnits === "Percent" ? "%" : "RPM"}`} />
            ))}
          </Group>
          <Group title="Power">
            {live.power_supplies.map((p) => (
              <Row key={p.Name} name={p.Name} status={p.Status}
                value={p.PowerOutputWatts == null ? "n/a" : `${p.PowerOutputWatts} W`} />
            ))}
            {live.redundancy.map((r) => (
              <Row key={r.Name} name={r.Name} status={r.Status} value={r.Mode ?? ""} />
            ))}
          </Group>
        </>
      )}

      <Group title="Hardware">
        <dl className="facts">
          <dt>Serial</dt><dd>{server.serial_number}</dd>
          <dt>BIOS</dt><dd>{server.bios_version}</dd>
          <dt>CPU</dt><dd>{server.processor_model}</dd>
          <dt>Memory</dt><dd>{server.memory}</dd>
          <dt>Power</dt><dd>{server.power_state}</dd>
          <dt>Location</dt><dd>Rack {server.rack}, U{server.position + 1}, zone {server.zone}</dd>
        </dl>
      </Group>
    </aside>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="group">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function Row({ name, value, status, color }: { name: string; value: string; status?: Status; color?: string }) {
  return (
    <div className="row">
      <span className={`health health-${tone(status)}`} title={status?.Health ?? "unknown"} />
      <span className="row-name">{name}</span>
      <span className="row-value" style={color ? { color } : undefined}>{value}</span>
    </div>
  );
}

function Sparkline({ points }: { points: HistoryPoint[] }) {
  const values = points.map((p) => p.value).filter((v): v is number => v != null);
  if (values.length < 2) return <p className="muted">Not enough history yet.</p>;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const path = values
    .map((v, i) => `${i ? "L" : "M"}${(i / (values.length - 1)) * 200},${38 - ((v - min) / span) * 34}`)
    .join(" ");
  return (
    <figure className="spark">
      <svg viewBox="0 0 200 40" preserveAspectRatio="none" role="img" aria-label="Intake temperature, last hour">
        <path d={path} fill="none" stroke={heatColor(values[values.length - 1])} strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
      <figcaption>Intake, last hour: {formatTemp(min)} – {formatTemp(max)}</figcaption>
    </figure>
  );
}
