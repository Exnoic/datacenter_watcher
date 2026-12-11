import { useDashboardData } from "../useDashboardData";
import { formatTemp } from "../heat";
import { Notifications } from "./Notifications";
import { RackView } from "./RackView";

export function Dashboard() {
  const { servers, sensors, temps, notifications, error, refresh } = useDashboardData();
  const intake = temps.servers.map((r) => r.value).filter((v): v is number => v != null);
  const unhealthy = servers.filter((s) => s.health !== "OK").length;

  return (
    <section className="dashboard">
      {error && <p className="banner">Cannot reach the API: {error}</p>}
      <div className="summary">
        <Stat label="Servers" value={String(servers.length)} />
        <Stat label="Not OK" value={String(unhealthy)} tone={unhealthy ? "bad" : undefined} />
        <Stat label="Hottest intake" value={formatTemp(intake.length ? Math.max(...intake) : null)} />
        <Stat label="Room sensors" value={String(sensors.length)} />
      </div>
      <Notifications notifications={notifications} onResolved={refresh} />
      <RackView servers={servers} sensors={sensors} temps={temps} />
    </section>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: "bad" | undefined }) {
  return (
    <div className={`stat${tone ? ` ${tone}` : ""}`}>
      <span className="stat-value">{value}</span>
      <span className="stat-label">{label}</span>
    </div>
  );
}
