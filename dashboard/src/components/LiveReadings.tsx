import { useEffect, useState } from "react";
import { getJson, toMessage } from "../api";
import { formatTemp, heatColor } from "../heat";
import type { LiveSensors, Status } from "./types";

const REFRESH_MS = 10000;

function tone(status?: Status): string {
  if (status?.state === "UnavailableOffline" || status?.state === "Absent") return "unknown";
  return (status?.health ?? "unknown").toLowerCase();
}

/** Live Redfish temperatures, fans and power for one server, polled every 10 s. */
export function LiveReadings({ serial }: { serial: string }) {
  const [live, setLive] = useState<LiveSensors>();
  const [error, setError] = useState<string>();

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const data = await getJson<LiveSensors>(`/api/servers/${encodeURIComponent(serial)}/sensors`);
        if (cancelled) return;
        setLive(data);
        setError(undefined);
      } catch (err) {
        if (!cancelled) setError(toMessage(err));
      }
    }
    void load();
    const id = setInterval(() => void load(), REFRESH_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [serial]);

  if (error) return <p className="banner">Live readings unavailable: {error}</p>;
  if (!live) return <p className="muted">Loading live readings…</p>;
  return (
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
            value={f.reading == null ? "n/a" : `${String(f.reading)} ${f.units === "Percent" ? "%" : "RPM"}`} />
        ))}
      </Group>
      <Group title="Power">
        {live.power_supplies.map((p) => (
          <Row key={p.name} name={p.name} status={p.status}
            value={p.output_watts == null ? "n/a" : `${String(p.output_watts)} W`} />
        ))}
        {live.redundancy.map((r) => (
          <Row key={r.name} name={r.name} status={r.status} value={r.mode ?? ""} />
        ))}
      </Group>
    </>
  );
}

export function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="group">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function Row({ name, value, status, color }: { name: string; value: string; status?: Status; color?: string | undefined }) {
  return (
    <div className="row">
      <span className={`health health-${tone(status)}`} title={status?.health ?? "unknown"} />
      <span className="row-name">{name}</span>
      <span className="row-value" style={color ? { color } : undefined}>{value}</span>
    </div>
  );
}
