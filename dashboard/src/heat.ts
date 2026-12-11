// Maps an intake temperature to a colour: cool blue (<=COOL) through amber to red (>=HOT).
export const COOL = 18;
export const HOT = 40;

export function heatColor(value: number | null | undefined): string {
  if (value == null) return "var(--unknown)";
  const t = Math.min(1, Math.max(0, (value - COOL) / (HOT - COOL)));
  return `hsl(${Math.round(210 - 210 * t)} 70% 45%)`;
}

export function formatTemp(value: number | null | undefined): string {
  return value == null ? "n/a" : `${value.toFixed(1)}°C`;
}

