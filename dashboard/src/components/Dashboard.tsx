import { useState } from "react";
import { useDashboardData } from "../useDashboardData";
import { formatTemp } from "../heat";
import { Notifications } from "./Notifications";
import { RackView } from "./RackView";
import { SensorPanel } from "./SensorPanel";
import { ServerPanel } from "./ServerPanel";

export function Dashboard() {
  const { servers, sensors, temps, error, refresh } = useDashboardData();
  const [selected, setSelected] = useState<string>();
  const [selectedSensor, setSelectedSensor] = useState<string>();
  const server = servers.find((s) => s.serial_number === selected);
  const sensor = sensors.find((s) => s.sensor_id === selectedSensor);

  const intake = temps.servers.map((r) => r.value).filter((v): v is number => v != null);
  const unhealthy = servers.filter((s) => s.health !== "OK").length;

  return (
    <section className="dashboard">
      {error && <p className="banner">Cannot reach the API: {error}</p>}
      <div className="summary">
        <Stat label="Servers" value={String(servers.length)} />
        <Stat label="Need attention" value={String(unhealthy)} tone={unhealthy ? "bad" : undefined} />
        <Stat label="Hottest intake" value={formatTemp(intake.length ? Math.max(...intake) : null)} />
        <Stat label="Room sensors" value={String(sensors.length)} />
      </div>
      <Notifications />
      <div className={`layout${server || sensor ? " has-panel" : ""}`}>
        <RackView
          servers={servers}
          sensors={sensors}
          temps={temps}
          selected={selected}
          selectedSensor={selectedSensor}
          onSelect={(id) => {
            setSelectedSensor(undefined);
            setSelected(id === selected ? undefined : id);
          }}
          onSelectSensor={(id) => {
            setSelected(undefined);
            setSelectedSensor(id === selectedSensor ? undefined : id);
          }}
        />
        {server && (
          <ServerPanel key={server.serial_number} server={server} onSaved={refresh}
            onClose={() => setSelected(undefined)} />
        )}
        {sensor && (
          <SensorPanel key={sensor.sensor_id} sensor={sensor} onSaved={refresh}
            onClose={() => setSelectedSensor(undefined)} />
        )}
      </div>
    </section>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: "bad" }) {
  return (
    <div className={`stat${tone ? ` ${tone}` : ""}`}>
      <span className="stat-value">{value}</span>
      <span className="stat-label">{label}</span>
    </div>
  );
}
