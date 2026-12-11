import type { NetworkSettings } from "./types";

function octets(value: string): number[] | undefined {
  const parts = value.trim().split(".");
  if (parts.length !== 4) return undefined;
  const nums = parts.map((p) => (/^\d{1,3}$/.test(p) ? Number(p) : NaN));
  return nums.every((n) => n >= 0 && n <= 255) ? nums : undefined;
}

function toInt(o: number[]): number {
  return ((o[0] ?? 0) * 2 ** 24) + ((o[1] ?? 0) << 16) + ((o[2] ?? 0) << 8) + (o[3] ?? 0);
}

/** A netmask is valid when its bits are contiguous ones followed by zeros (and not all zeros/ones). */
export function isValidNetmask(value: string): boolean {
  const o = octets(value);
  if (!o) return false;
  const n = toInt(o);
  if (n === 0 || n === 2 ** 32 - 1) return false;
  const inverted = 2 ** 32 - 1 - n;
  return (inverted & (inverted + 1)) === 0;
}

export function isValidIp(value: string): boolean {
  return octets(value) !== undefined;
}

/** Returns a list of human-readable problems; empty means the settings are consistent. */
export function validateNetwork({ ip, gateway, netmask }: NetworkSettings): string[] {
  const errors: string[] = [];
  const ipO = octets(ip);
  const gwO = octets(gateway);
  if (!ipO) errors.push("IP address is not a valid IPv4 address.");
  if (!gwO) errors.push("Gateway is not a valid IPv4 address.");
  if (!isValidNetmask(netmask)) errors.push("Netmask is not valid (e.g. 255.255.255.0).");
  if (errors.length) return errors;
  const maskO = octets(netmask);
  if (!ipO || !gwO || !maskO) return errors;
  const mask = toInt(maskO);
  const net = (v: number) => (v & mask) >>> 0;
  if (net(toInt(ipO)) !== net(toInt(gwO))) errors.push("Gateway is not in the same subnet as the IP address.");
  if (toInt(ipO) === toInt(gwO)) errors.push("Gateway must differ from the IP address.");
  return errors;
}
