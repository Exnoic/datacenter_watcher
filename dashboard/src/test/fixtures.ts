import type { AlertSettings, Notification, Sensor, Server } from "../components/types";

export function makeServer(overrides: Partial<Server> = {}): Server {
  return {
    serial_number: "SN1",
    name: "web-1",
    ip: "10.0.0.1",
    model: "R740",
    health: "OK",
    bios_version: "2.1",
    manufacturer: "Dell",
    power_state: "On",
    processor_model: "Xeon",
    memory: "64 GiB",
    rack: 1,
    position: 0,
    zone: 1,
    temp_threshold: null,
    ...overrides,
  };
}

export function makeSensor(overrides: Partial<Sensor> = {}): Sensor {
  return { sensor_id: "S1", ip: "10.0.1.1", location: "Front top", rack: 1, position: 0, zone: 1, temp_threshold: null, ...overrides };
}

export function makeNotification(overrides: Partial<Notification> = {}): Notification {
  return {
    id: 1,
    key: "k1",
    message: "Fan failed",
    kind: "fan",
    severity: "critical",
    created_at: "2026-12-11T00:00:00Z",
    resolved_at: null,
    ...overrides,
  };
}

/** Minimal `Response` stand-in for stubbing `fetch`. */
export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export function makeSettings(overrides: Partial<AlertSettings> = {}): AlertSettings {
  return {
    default_temp_threshold: 32, temperature_enabled: true, airflow_enabled: true, airflow_rise_delta: 3, temp_clear_margin: 1,
    limits: { temp_threshold: [10, 60], airflow_rise_delta: [0.5, 20], temp_clear_margin: [0, 10] }, ...overrides,
  };
}
