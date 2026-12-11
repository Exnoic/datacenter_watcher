import { useDashboardData } from "../useDashboardData";
import { ThresholdForm } from "./ThresholdForm";
import { effectiveThreshold } from "./types";
import { formatTemp, heatColor } from "../heat";
import { routeHref } from "../route";
import { DetailLayout, NotFound } from "./DetailLayout";
import { EditForm } from "./EditForm";
import { Group } from "./LiveReadings";
import { TemperatureHistory } from "./TemperatureHistory";

/** Full page for one room sensor: temperature history, the servers it covers, and the edit form. */
export function SensorPage({ sensorId }: { sensorId: string }) {
  const { servers, sensors, temps, settings, error, loaded, refresh } = useDashboardData();
  const sensor = sensors.find((s) => s.sensor_id === sensorId);
  if (!sensor) return <NotFound what="sensor" id={sensorId} loaded={loaded} error={error} />;
  const reading = temps.sensors.find((r) => r.id === sensorId)?.value ?? null;
  const covered = servers.filter((s) => s.rack === sensor.rack && s.zone === sensor.zone)
    .sort((a, b) => a.position - b.position);
  const title = sensor.location || sensor.sensor_id;

  return (
    <DetailLayout title={title} subtitle={`Room sensor ${sensor.sensor_id} · ${sensor.ip}`}>
      {error && <p className="banner">Cannot reach the API: {error}</p>}
      <div className="detail-grid">
        <div className="detail-main">
          <div className="card now">
            <span className="muted">Air temperature now</span>
            <span className="now-value" style={{ color: heatColor(reading) }}>{formatTemp(reading)}</span>
          </div>
          <TemperatureHistory kind="sensors" id={sensorId} label="Air"
            threshold={effectiveThreshold(sensor.temp_threshold, settings)} />
        </div>
        <aside className="detail-side card" aria-label="Sensor details">
          <Group title={`Servers in rack ${String(sensor.rack)}, zone ${String(sensor.zone)}`}>
            {covered.length === 0 && <p className="muted">None.</p>}
            <ul className="plain">
              {covered.map((s) => (
                <li key={s.serial_number}>
                  <a href={routeHref({ page: "server", id: s.serial_number })}>{s.name}</a>
                </li>
              ))}
            </ul>
          </Group>
          <Group title="Edit">
            <EditForm key={`${sensor.location}|${String(sensor.rack)}|${String(sensor.position)}|${String(sensor.zone)}`}
              url={`/api/sensors/${encodeURIComponent(sensorId)}`} nameField="location" name={sensor.location}
              placement={sensor} onSaved={refresh} />
          </Group>
          <Group title="Temperature alert">
            <ThresholdForm key={String(sensor.temp_threshold)} kind="sensors" id={sensorId}
              own={sensor.temp_threshold} settings={settings} onSaved={refresh} />
          </Group>
        </aside>
      </div>
    </DetailLayout>
  );
}
