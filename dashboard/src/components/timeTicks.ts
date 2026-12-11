const MIN = 60000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;
const STEPS = [5 * MIN, 10 * MIN, 15 * MIN, 30 * MIN, HOUR, 2 * HOUR, 4 * HOUR, 6 * HOUR, 12 * HOUR, DAY, 2 * DAY, 5 * DAY, 7 * DAY];

export interface TimeTicks {
  ticks: number[];
  /** Ticks are whole days (local midnight), so label them by date. */
  byDay: boolean;
}

/** Ticks on round local times (whole hours, or midnights for day-scale ranges), at most `max`. */
export function timeTicks(from: number, to: number, max = 8): TimeTicks {
  const step = STEPS.find((s) => (to - from) / s <= max) ?? DAY * 7;
  const ticks: number[] = [];
  if (step >= DAY) {
    const days = step / DAY;
    const d = new Date(from);
    d.setHours(0, 0, 0, 0);
    while (d.getTime() < from) d.setDate(d.getDate() + 1);
    for (; d.getTime() <= to; d.setDate(d.getDate() + days)) ticks.push(d.getTime());
  } else {
    const offset = new Date(from).getTimezoneOffset() * MIN; // align to local, not UTC, wall-clock
    for (let t = Math.ceil((from - offset) / step) * step + offset; t <= to; t += step) ticks.push(t);
  }
  return { ticks, byDay: step >= DAY };
}
