import { EditForm } from "./EditForm";
import type { Sensor } from "./types";

export function SensorPanel({ sensor, onClose, onSaved }: { sensor: Sensor; onClose: () => void; onSaved: () => void }) {
  return (
    <aside className="panel" aria-label={`${sensor.location || sensor.sensor_id} details`}>
      <header>
        <div>
          <h2>{sensor.location || sensor.sensor_id}</h2>
          <p className="muted">Room sensor {sensor.sensor_id} · {sensor.ip}</p>
        </div>
        <button type="button" onClick={onClose} aria-label="Close panel">✕</button>
      </header>
      <EditForm url={`/api/sensors/${sensor.sensor_id}`} nameField="location" name={sensor.location} placement={sensor} onSaved={onSaved} />
    </aside>
  );
}
