import { useState, type MouseEvent } from "react";
import { niceTicks } from "./niceTicks";
import { timeTicks } from "./timeTicks";
import { formatTemp, heatColor } from "../heat";
import type { HistoryPoint } from "./types";

const W = 720;
const H = 280;
const M = { top: 12, right: 16, bottom: 28, left: 44 };
const PLOT_W = W - M.left - M.right;
const PLOT_H = H - M.top - M.bottom;

interface Plotted { t: number; point: HistoryPoint }

function formatTime(ms: number, byDay: boolean): string {
  const d = new Date(ms);
  return byDay
    ? d.toLocaleDateString([], { month: "short", day: "numeric" })
    : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/**
 * Temperature over time on a real time axis (so gaps look like gaps), with the
 * min–max band of each bucket on downsampled ranges, an alert-threshold line and a hover tooltip.
 */
export function TemperatureChart({ points, rangeMinutes, to, label, threshold }: {
  points: HistoryPoint[];
  rangeMinutes: number;
  /** Right edge of the time axis, epoch ms. */
  to: number;
  label: string;
  /** Alert limit in °C, drawn as a dashed line; null draws none. */
  threshold: number | null;
}) {
  const [hover, setHover] = useState<number>();
  const from = to - rangeMinutes * 60000;
  const plotted: Plotted[] = points.map((p) => ({ t: Date.parse(p.timestamp), point: p }));
  const numeric = plotted.filter((p) => p.point.value != null);
  if (numeric.length < 2) {
    return <p className="muted chart-empty">Not enough history in this range yet.</p>;
  }

  const lows = plotted.map((p) => p.point.min ?? p.point.value).filter((v): v is number => v != null);
  const highs = plotted.map((p) => p.point.max ?? p.point.value).filter((v): v is number => v != null);
  const yTicks = niceTicks(Math.min(...lows, ...(threshold === null ? [] : [threshold - 4])),
    Math.max(...highs, ...(threshold === null ? [] : [threshold + 2])));
  const yLo = yTicks[0] ?? 0;
  const yHi = yTicks[yTicks.length - 1] ?? 1;
  const x = (t: number) => M.left + ((t - from) / (to - from)) * PLOT_W;
  const y = (v: number) => M.top + (1 - (v - yLo) / (yHi - yLo)) * PLOT_H;
  const { ticks: xTicks, byDay } = timeTicks(from, to);

  // Break the line where a reading is missing instead of drawing across the gap.
  const segments: Plotted[][] = [];
  let run: Plotted[] = [];
  for (const p of plotted) {
    if (p.point.value == null) {
      if (run.length) segments.push(run);
      run = [];
    } else {
      run.push(p);
    }
  }
  if (run.length) segments.push(run);
  const path = (seg: Plotted[]) =>
    seg.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.point.value ?? 0).toFixed(1)}`).join(" ");
  const band = plotted.filter((p) => p.point.min != null && p.point.max != null && p.point.min !== p.point.max);
  const bandPath = band.length < 2 ? "" : `${band.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.point.max ?? 0).toFixed(1)}`).join(" ")} ${[...band].reverse().map((p) => `L${x(p.t).toFixed(1)},${y(p.point.min ?? 0).toFixed(1)}`).join(" ")} Z`;

  const last = numeric[numeric.length - 1]?.point.value ?? null;
  const color = heatColor(last);
  const shown = hover == null ? undefined : numeric[hover];

  function onMove(e: MouseEvent<SVGSVGElement>) {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * W;
    let best = 0;
    numeric.forEach((p, i) => {
      if (Math.abs(x(p.t) - px) < Math.abs(x(numeric[best]?.t ?? 0) - px)) best = i;
    });
    setHover(best);
  }

  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${String(W)} ${String(H)}`} role="img"
        aria-label={`${label} temperature: ${formatTemp(Math.min(...lows))} to ${formatTemp(Math.max(...highs))}, latest ${formatTemp(last)}`}
        onMouseMove={onMove} onMouseLeave={() => { setHover(undefined); }}>
        {yTicks.map((v) => (
          <g key={v}>
            <line x1={M.left} x2={W - M.right} y1={y(v)} y2={y(v)} className="chart-grid" />
            <text x={M.left - 6} y={y(v) + 4} textAnchor="end" className="chart-tick">{v}°</text>
          </g>
        ))}
        {xTicks.map((t) => (
          <text key={t} x={x(t)} y={H - 8} textAnchor="middle" className="chart-tick">{formatTime(t, byDay)}</text>
        ))}
        {threshold !== null && (
          <>
            <line x1={M.left} x2={W - M.right} y1={y(threshold)} y2={y(threshold)} className="chart-alert" data-testid="alert-line" />
            <text x={W - M.right - 4} y={y(threshold) - 4} textAnchor="end" className="chart-alert-label">Alert {threshold}°C</text>
          </>
        )}
        {bandPath && <path d={bandPath} fill={color} opacity="0.18" data-testid="band" />}
        {segments.map((seg) => (
          seg.length === 1
            ? <circle key={seg[0]?.t} cx={x(seg[0]?.t ?? 0)} cy={y(seg[0]?.point.value ?? 0)} r="2" fill={color} />
            : <path key={seg[0]?.t} d={path(seg)} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" />
        ))}
        {shown && (
          <g pointerEvents="none">
            <line x1={x(shown.t)} x2={x(shown.t)} y1={M.top} y2={M.top + PLOT_H} className="chart-cursor" />
            <circle cx={x(shown.t)} cy={y(shown.point.value ?? 0)} r="4" fill={color} stroke="var(--surface)" strokeWidth="2" />
          </g>
        )}
      </svg>
      {shown && (
        <div className="chart-tip" role="status"
          style={{ left: `${String((x(shown.t) / W) * 100)}%` }}>
          <strong>{formatTemp(shown.point.value)}</strong>
          {shown.point.min !== shown.point.max && (
            <span> ({formatTemp(shown.point.min)} – {formatTemp(shown.point.max)})</span>
          )}
          <br />
          {new Date(shown.t).toLocaleString()}
        </div>
      )}
    </figure>
  );
}
