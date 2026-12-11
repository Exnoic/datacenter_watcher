import { COOL, HOT, formatTemp, heatColor } from "./heat";

describe("heatColor", () => {
  it("uses the unknown colour for missing readings", () => {
    expect(heatColor(null)).toBe("var(--unknown)");
    expect(heatColor(undefined)).toBe("var(--unknown)");
  });

  it("is blue at or below COOL and red at or above HOT", () => {
    expect(heatColor(COOL)).toBe("hsl(210 70% 45%)");
    expect(heatColor(COOL - 50)).toBe("hsl(210 70% 45%)");
    expect(heatColor(HOT)).toBe("hsl(0 70% 45%)");
    expect(heatColor(HOT + 50)).toBe("hsl(0 70% 45%)");
  });

  it("treats 0 as a real (cold) reading, not as missing", () => {
    expect(heatColor(0)).toBe("hsl(210 70% 45%)");
  });

  it("moves monotonically from blue to red", () => {
    const hue = (v: number) => Number(/hsl\((\d+)/.exec(heatColor(v))?.[1]);
    expect(hue(25)).toBeGreaterThan(hue(30));
    expect(hue(30)).toBeGreaterThan(hue(35));
  });
});

describe("formatTemp", () => {
  it("formats to one decimal", () => {
    expect(formatTemp(23.456)).toBe("23.5°C");
    expect(formatTemp(0)).toBe("0.0°C");
  });
  it("shows n/a for missing values", () => {
    expect(formatTemp(null)).toBe("n/a");
    expect(formatTemp(undefined)).toBe("n/a");
  });
});
