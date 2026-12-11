import { formatTemp, heatColor } from "../heat";
import type { LatestTemperatures, Sensor, Server } from "./types";

interface Props {
  servers: Server[];
  sensors: Sensor[];
  temps: LatestTemperatures;
  selected?: string | undefined;
  onSelect: (serial: string) => void;
}

export function RackView({ servers, sensors, temps, selected, onSelect }: Props) {
  const valueOf = (list: LatestTemperatures["servers"], id: string) =>
    list.find((r) => r.id === id)?.value ?? null;

  const racks = [...new Set(servers.map((s) => s.rack))].sort((a, b) => a - b);

  return (
    <div className="racks">
      {racks.map((rack) => {
        const inRack = servers.filter((s) => s.rack === rack).sort((a, b) => a.position - b.position);
        const zones = [...new Set(inRack.map((s) => s.zone))].sort((a, b) => a - b);
        return (
          <div className="rack" key={rack}>
            <h2>Rack {rack}</h2>
            {zones.map((zone) => {
              const sensor = sensors.find((s) => s.rack === rack && s.zone === zone);
              const zoneTemp = sensor ? valueOf(temps.sensors, sensor.sensor_id) : null;
              return (
                <div className="zone" key={zone}>
                  {sensor && (
                    <div className="zone-head">
                      <span>{sensor.location || `Zone ${zone}`}</span>
                      <span className="zone-temp" style={{ color: heatColor(zoneTemp) }}>
                        {formatTemp(zoneTemp)}
                      </span>
                    </div>
                  )}
                  {inRack.filter((s) => s.zone === zone).map((s) => {
                    const temp = valueOf(temps.servers, s.serial_number);
                    return (
                      <button
                        type="button"
                        key={s.serial_number}
                        className={`slot${selected === s.serial_number ? " selected" : ""}`}
                        aria-pressed={selected === s.serial_number}
                        onClick={() => {
                          onSelect(s.serial_number);
                        }}
                      >
                        <span className={`health health-${s.health.toLowerCase()}`} title={s.health} />
                        <span className="slot-pos">U{s.position + 1}</span>
                        <span className="slot-name">{s.name}</span>
                        <span className="slot-model">{s.model}</span>
                        <span className="slot-temp" style={{ background: heatColor(temp) }}>
                          {formatTemp(temp)}
                        </span>
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>
        );
      })}
      <Legend />
    </div>
  );
}

function Legend() {
  return (
    <div className="legend" aria-hidden="true">
      <span>18°C</span>
      <span className="legend-bar" />
      <span>40°C</span>
      <span>intake temperature</span>
    </div>
  );
}
