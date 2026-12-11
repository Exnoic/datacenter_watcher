import type { NetworkSettings } from "./types";

const MAX_U32 = 2 ** 32 - 1;

/** Dotted quad, no leading zeros (some tools read `010` as octal). */
function toInt(value: string): number | undefined {
  const parts = value.trim().split(".");
  if (parts.length !== 4) return undefined;
  let n = 0;
  for (const p of parts) {
    if (!/^(0|[1-9]\d{0,2})$/.test(p) || Number(p) > 255) return undefined;
    n = n * 256 + Number(p);
  }
  return n;
}

/** A netmask is contiguous ones followed by zeros, and neither all zeros nor all ones. */
function isContiguousMask(n: number): boolean {
  if (n === 0 || n === MAX_U32) return false;
  const inverted = MAX_U32 - n;
  return (inverted & (inverted + 1)) === 0;
}

export function isValidNetmask(value: string): boolean {
  const n = toInt(value);
  return n !== undefined && isContiguousMask(n);
}

export function isValidIp(value: string): boolean {
  return toInt(value) !== undefined;
}

/** First octet 0, loopback (127) and multicast/reserved (224+) are never host addresses. */
function isUsableUnicast(n: number): boolean {
  const first = Math.floor(n / 2 ** 24);
  return first !== 0 && first !== 127 && first < 224;
}

/** Returns human-readable problems; an empty list means the settings are consistent. */
export function validateNetwork({ ip, gateway, netmask }: NetworkSettings): string[] {
  const errors: string[] = [];
  const ipN = toInt(ip);
  const gwN = toInt(gateway);
  const mask = toInt(netmask);
  if (ipN === undefined) errors.push("IP address is not a valid IPv4 address.");
  else if (!isUsableUnicast(ipN)) errors.push("IP address must be a usable unicast address (not 0.x, 127.x or 224+).");
  if (gwN === undefined) errors.push("Gateway is not a valid IPv4 address.");
  else if (!isUsableUnicast(gwN)) errors.push("Gateway must be a usable unicast address (not 0.x, 127.x or 224+).");
  if (mask === undefined || !isContiguousMask(mask)) errors.push("Netmask is not valid (e.g. 255.255.255.0).");
  else if (mask > 0xfffffffc) errors.push("Netmask must leave room for hosts (/30 or larger; /31 and /32 are not supported).");
  if (errors.length || ipN === undefined || gwN === undefined || mask === undefined) return errors;

  const network = (v: number) => (v & mask) >>> 0;
  const broadcast = (v: number) => (network(v) | (~mask >>> 0)) >>> 0;
  if (network(ipN) !== network(gwN)) errors.push("Gateway is not in the same subnet as the IP address.");
  if (ipN === gwN) errors.push("Gateway must differ from the IP address.");
  if (ipN === network(ipN)) errors.push("IP address is the network address of the subnet.");
  if (ipN === broadcast(ipN)) errors.push("IP address is the broadcast address of the subnet.");
  if (gwN === network(gwN)) errors.push("Gateway is the network address of the subnet.");
  if (gwN === broadcast(gwN)) errors.push("Gateway is the broadcast address of the subnet.");
  return errors;
}

/** A number typed into a form field: blank, NaN and Infinity are not numbers. */
export function parseNumber(text: string): number | null {
  if (text.trim() === "") return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

export function checkRange(value: number | null, [lo, hi]: [number, number], what: string): string | undefined {
  if (value === null) return `${what} must be a number`;
  return value < lo || value > hi ? `${what} must be between ${String(lo)} and ${String(hi)}` : undefined;
}

/** Bounds used until the server has told us its own (they match thresholds.py). */
export const FALLBACK_LIMITS: [number, number] = [10, 60];
