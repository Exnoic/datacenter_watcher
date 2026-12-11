import { useEffect, useRef, useState } from "react";
import { COOL, HOT, formatTemp, heatColor } from "../heat";
import { EditForm } from "./EditForm";
import type { HistoryPoint, LiveSensors, Server, Status } from "./types";

const REFRESH_MS = 10000;

function tone(status?: Status): string {
  if (status?.state === "UnavailableOffline" || status?.state === "Absent") return "unknown";
  return (status?.health ?? "unknown").toLowerCase();
}

export function ServerPanel({ server, onClose, onSaved }: { server: Server; onClose: () => void; onSaved: () => void }) {
  const [live, setLive] = useState<LiveSensors>();
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [error, setError] = useState<string>();
  const panelRef = useRef<HTMLElement>(null);
  const serial = server.serial_number;

  // On narrow screens the panel sits below the rack; bring it into view.
  useEffect(() => {
    panelRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, []);

  // History comes from the database, so it loads even when the BMC is down.
  useEffect(() => {
    let cancelled = false;
    async function load() {
      const res = await fetch(`/api/servers/${serial}/history?minutes=60`).catch(() => null);
      if (res?.ok && !cancelled) setHistory(await res.json());
    }
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [serial]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const res = await fetch(`/api/servers/${serial}/sensors`);
        if (!res.ok) {
          const body = await res.json().catch(() => ({}));
          throw new Error(body.detail ?? body.error ?? `HTTP ${res.status}`);
        }
        const data = await res.json();
        if (cancelled) return;
        setLive(data);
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
    <aside className="panel" ref={panelRef} aria-label={`${server.name} details`}>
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
              <Row key={t.name} name={t.name} status={t.status} value={formatTemp(t.celsius)}
                color={t.context === "Intake" ? heatColor(t.celsius) : undefined} />
            ))}
          </Group>
          <Group title="Fans">
            {live.fans.map((f) => (
              <Row key={f.name} name={f.name} status={f.status}
                value={f.reading == null ? "n/a" : `${f.reading} ${f.units === "Percent" ? "%" : "RPM"}`} />
            ))}
          </Group>
          <Group title="Power">
            {live.power_supplies.map((p) => (
              <Row key={p.name} name={p.name} status={p.status}
                value={p.output_watts == null ? "n/a" : `${p.output_watts} W`} />
            ))}
            {live.redundancy.map((r) => (
              <Row key={r.name} name={r.name} status={r.status} value={r.mode ?? ""} />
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
      <span className={`health health-${tone(status)}`} title={status?.health ?? "unknown"} />
      <span className="row-name">{name}</span>
      <span className="row-value" style={color ? { color } : undefined}>{value}</span>
    </div>
  );
}

// Fixed axis (the same range as the rack heat colours) so small wobbles look small.
function Sparkline({ points }: { points: HistoryPoint[] }) {
  const values = points.map((p) => p.value).filter((v): v is number => v != null);
  if (values.length < 2) return <p className="muted">Not enough history yet.</p>;
  const y = (v: number) => 38 - Math.min(1, Math.max(0, (v - COOL) / (HOT - COOL))) * 34;
  const path = values
    .map((v, i) => `${i ? "L" : "M"}${(i / (values.length - 1)) * 200},${y(v)}`)
    .join(" ");
  return (
    <figure className="spark">
      <div className="spark-plot">
        <span className="spark-axis"><span>{HOT}°</span><span>{COOL}°</span></span>
        <svg viewBox="0 0 200 40" preserveAspectRatio="none" role="img" aria-label="Intake temperature, last hour">
          <path d={path} fill="none" stroke={heatColor(values[values.length - 1])} strokeWidth="2" vectorEffect="non-scaling-stroke" />
        </svg>
      </div>
      <figcaption>Intake, last hour: {formatTemp(Math.min(...values))} – {formatTemp(Math.max(...values))}</figcaption>
    </figure>
  );
}
