/** Round the span up to a 1/2/5 step so the axis lands on readable numbers. */
export function niceTicks(lo: number, hi: number, target = 5): number[] {
  const span = Math.max(hi - lo, 1);
  const raw = span / target;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = ([1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw)) ?? raw;
  const ticks: number[] = [];
  for (let v = Math.floor(lo / step) * step; ; v += step) {
    ticks.push(Math.round(v * 1e6) / 1e6);
    if (v >= hi - step * 1e-9) break; // the last tick must cover the data
  }
  return ticks;
}
