// Shapes mirror the SQLModel tables in ../../models.py

export type Server = {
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
};

export type Sensor = {
  sensor_id: string;
  ip: string;
  location: string;
  rack: number;
  position: number;
  zone: number;
};

export type Temperature = {
  id: number;
  value: number | null;
  timestamp: string;
  server_serial: string | null;
  sensor_id: string | null;
};

export type Notification = {
  id: number;
  key: string;
  message: string;
  kind: string;
  severity: "critical" | "warning";
  created_at: string;
  resolved_at: string | null;
};

export type LatestReading = { id: string; value: number | null; timestamp: string };
export type LatestTemperatures = { servers: LatestReading[]; sensors: LatestReading[] };
export type HistoryPoint = { timestamp: string; value: number | null };

// Redfish status block; State "UnavailableOffline" means "no data", not "broken".
export type Status = { State?: string | null; Health?: string | null };

export type LiveSensors = {
  health: string;
  temperatures: { Name: string; ReadingCelsius: number | null; PhysicalContext?: string | null;
    UpperThresholdCritical?: number | null; Status?: Status }[];
  fans: { Name: string; Reading: number | null; ReadingUnits?: string | null; Status?: Status }[];
  power_supplies: { Name: string; PowerOutputWatts?: number | null;
    PowerCapacityWatts?: number | null; Status?: Status }[];
  redundancy: { Name: string; Mode?: string | null; Status?: Status }[];
};
