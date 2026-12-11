import { useDashboardData } from "../useDashboardData";
import { ThresholdForm } from "./ThresholdForm";
import { effectiveThreshold } from "./types";
import { formatTemp, heatColor } from "../heat";
import { DetailLayout, NotFound } from "./DetailLayout";
import { EditForm } from "./EditForm";
import { Group, LiveReadings } from "./LiveReadings";
import { TemperatureHistory } from "./TemperatureHistory";

/** Full page for one server: temperature history, live Redfish readings, hardware and edit form. */
export function ServerPage({ serial }: { serial: string }) {
  const { servers, temps, settings, error, loaded, refresh } = useDashboardData();
  const server = servers.find((s) => s.serial_number === serial);
  if (!server) return <NotFound what="server" id={serial} loaded={loaded} error={error} />;
  const intake = temps.servers.find((r) => r.id === serial)?.value ?? null;

  return (
    <DetailLayout title={server.name} subtitle={`${server.manufacturer} ${server.model} · ${server.ip}`}>
      {error && <p className="banner">Cannot reach the API: {error}</p>}
      <div className="detail-grid">
        <div className="detail-main">
          <div className="card now">
            <span className="muted">Intake now</span>
            <span className="now-value" style={{ color: heatColor(intake) }}>{formatTemp(intake)}</span>
            <span className={`health health-${server.health.toLowerCase()}`} title={server.health} />
            <span>{server.health}</span>
          </div>
          <TemperatureHistory kind="servers" id={serial} label="Intake"
            threshold={effectiveThreshold(server.temp_threshold, settings)} />
          <div className="card"><LiveReadings serial={serial} /></div>
        </div>
        <aside className="detail-side card" aria-label="Server details">
          <Group title="Hardware">
            <dl className="facts">
              <dt>Serial</dt><dd>{server.serial_number}</dd>
              <dt>BIOS</dt><dd>{server.bios_version}</dd>
              <dt>CPU</dt><dd>{server.processor_model}</dd>
              <dt>Memory</dt><dd>{server.memory}</dd>
              <dt>Power</dt><dd>{server.power_state}</dd>
              <dt>Location</dt><dd>Rack {server.rack}, U{server.position + 1}, zone {server.zone}</dd>
            </dl>
          </Group>
          <Group title="Edit">
            <EditForm key={`${server.name}|${String(server.rack)}|${String(server.position)}|${String(server.zone)}`}
              url={`/api/servers/${encodeURIComponent(serial)}`} nameField="name" name={server.name}
              placement={server} onSaved={refresh} />
          </Group>
          <Group title="Temperature alert">
            <ThresholdForm key={String(server.temp_threshold)} kind="servers" id={serial}
              own={server.temp_threshold} settings={settings} onSaved={refresh} />
          </Group>
        </aside>
      </div>
    </DetailLayout>
  );
}
