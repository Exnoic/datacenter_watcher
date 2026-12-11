import { timeTicks } from "./timeTicks";

const HOUR = 3600000;
const to = new Date(2026, 11, 11, 11, 52).getTime(); // local time, so the test is timezone independent

describe("timeTicks", () => {
  it("puts hourly-scale ticks on whole local hours, evenly spaced and inside the range", () => {
    const { ticks, byDay } = timeTicks(to - 24 * HOUR, to);
    expect(byDay).toBe(false);
    expect(ticks.length).toBeLessThanOrEqual(8);
    expect(ticks.every((t) => new Date(t).getMinutes() === 0)).toBe(true);
    expect(ticks.every((t) => t >= to - 24 * HOUR && t <= to)).toBe(true);
    expect(new Set(ticks.slice(1).map((t, i) => t - (ticks[i] ?? 0)))).toEqual(new Set([4 * HOUR]));
  });

  it("puts day-scale ticks on local midnights", () => {
    const { ticks, byDay } = timeTicks(to - 7 * 24 * HOUR, to);
    expect(byDay).toBe(true);
    expect(ticks).toHaveLength(7);
    expect(ticks.every((t) => new Date(t).getHours() === 0 && new Date(t).getMinutes() === 0)).toBe(true);
    expect(new Date(ticks[0] ?? 0).getDate()).toBe(5);
  });

  it("thins ticks out on 30 days", () => {
    const { ticks } = timeTicks(to - 30 * 24 * HOUR, to);
    expect(ticks.length).toBeLessThanOrEqual(8);
    expect(ticks.length).toBeGreaterThan(3);
  });

  it("uses 10 minute ticks for an hour", () => {
    const { ticks } = timeTicks(to - HOUR, to);
    expect(ticks.every((t) => new Date(t).getMinutes() % 10 === 0)).toBe(true);
  });
});
