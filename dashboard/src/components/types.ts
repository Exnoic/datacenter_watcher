// Shapes mirror the SQLModel tables in ../../models.py

export interface Server {
  serial_number: string;
  name: string;
  ip: string;
  model: string;
  health: string;
  bios_version: string;
  manufacturer: string;
  power_state: string;
  processor_model: string;
  memory: string;
  rack: number;
  position: number;
  zone: number;
  /** Own alert limit in °C; null = the global default. */
  temp_threshold: number | null;
}

export interface Sensor {
  sensor_id: string;
  ip: string;
  location: string;
  rack: number;
  position: number;
  zone: number;
  temp_threshold: number | null;
}

export interface Temperature {
  id: number;
  value: number | null;
  timestamp: string;
  server_serial: string | null;
  sensor_id: string | null;
}

export interface Notification {
  id: number;
  key: string;
  message: string;
  kind: string;
  severity: "critical" | "warning";
  created_at: string;
  resolved_at: string | null;
}

export interface LatestReading { id: string; value: number | null; timestamp: string }
export interface LatestTemperatures { servers: LatestReading[]; sensors: LatestReading[] }
/** One reading, or one bucket of a downsampled range (`value` is the average). */
export interface HistoryPoint { timestamp: string; value: number | null; min: number | null; max: number | null }

// Mirrors schemas.py. state "UnavailableOffline" means "no data", not "broken".
export interface Status { state: string | null; health: string | null }

export interface LiveSensors {
  health: string;
  temperatures: { name: string; celsius: number | null; context: string | null; status: Status }[];
  fans: { name: string; reading: number | null; units: string | null; status: Status }[];
  power_supplies: { name: string; output_watts: number | null; status: Status }[];
  redundancy: { name: string; mode: string | null; status: Status }[];
}

/** Global alert rules (GET/PUT /api/settings). */
export interface AlertSettings {
  default_temp_threshold: number;
  temperature_enabled: boolean;
  airflow_enabled: boolean;
  airflow_rise_delta: number;
  temp_clear_margin: number;
  limits: {
    temp_threshold: [number, number]; airflow_rise_delta: [number, number]; temp_clear_margin: [number, number];
  };
}
export type AlertSettingsInput = Omit<AlertSettings, "limits">;

/** The limit shown on a device's chart: its own, else the default; null when unknown or alerts are off. */
export function effectiveThreshold(own: number | null, settings: AlertSettings | null): number | null {
  if (settings && !settings.temperature_enabled) return null;
  return own ?? settings?.default_temp_threshold ?? null;
}
