import { useState } from "react";
import { useTemperatureHistory } from "../useTemperatureHistory";
import { formatTemp } from "../heat";
import { RANGES } from "./ranges";
import { TemperatureChart } from "./TemperatureChart";

/** Range picker + chart + min/avg/max summary for one server or sensor. */
export function TemperatureHistory({ kind, id, label, threshold }: {
  kind: "servers" | "sensors"; id: string; label: string; threshold: number | null;
}) {
  const [minutes, setMinutes] = useState<number>(RANGES[1].minutes);
  const { points, asOf, loading, error } = useTemperatureHistory(kind, id, minutes);
  const values = points.map((p) => p.value).filter((v): v is number => v != null);
  const mins = points.map((p) => p.min).filter((v): v is number => v != null);
  const maxs = points.map((p) => p.max).filter((v): v is number => v != null);

  return (
    <section className="card history" aria-label="Temperature history">
      <header className="history-head">
        <h3>Temperature</h3>
        <div role="group" aria-label="Time range" className="ranges">
          {RANGES.map((r) => (
            <button key={r.label} type="button" aria-pressed={minutes === r.minutes}
              onClick={() => { setMinutes(r.minutes); }}>{r.label}</button>
          ))}
        </div>
      </header>
      {error && <p className="banner">Could not refresh history: {error}</p>}
      {loading && !points.length
        ? <p className="muted">Loading history…</p>
        : <TemperatureChart points={points} rangeMinutes={minutes} to={asOf} label={label} threshold={threshold} />}
      {values.length > 0 && (
        <dl className="facts history-stats">
          <dt>Min</dt><dd>{formatTemp(Math.min(...mins))}</dd>
          <dt>Average</dt><dd>{formatTemp(values.reduce((a, b) => a + b, 0) / values.length)}</dd>
          <dt>Max</dt><dd>{formatTemp(Math.max(...maxs))}</dd>
        </dl>
      )}
    </section>
  );
}
