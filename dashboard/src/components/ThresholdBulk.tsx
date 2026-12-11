import { useEffect, useState, type SyntheticEvent } from "react";
import { getJson, toMessage } from "../api";
import { setThresholds, type DeviceKind } from "../config/configApi";
import { toggled } from "../config/selection";
import type { Selection } from "../config/types";
import { FALLBACK_LIMITS, checkRange, parseNumber } from "../config/validation";
import { ServerPicker } from "./ServerPicker";
import type { Sensor } from "./types";

/** Sets (or resets to the default) the temperature limit of many servers or room sensors at once. */
export function ThresholdBulk() {
  const [kind, setKind] = useState<DeviceKind>("servers");
  const [servers, setServers] = useState<Selection>(new Map());
  const [sensorIds, setSensorIds] = useState<ReadonlySet<string>>(new Set());
  const [sensors, setSensors] = useState<Sensor[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [message, setMessage] = useState<string>();

  useEffect(() => {
    getJson<Sensor[]>("/api/sensors").then(setSensors, (e: unknown) => { setError(toMessage(e)); });
  }, []);

  const ids = kind === "servers" ? [...servers.keys()] : [...sensorIds];

  async function apply(e: SyntheticEvent | null, threshold: number | null) {
    e?.preventDefault();
    setBusy(true);
    setError(undefined);
    setMessage(undefined);
    try {
      const { updated } = await setThresholds(kind, ids, threshold);
      const what = `${String(updated)} ${kind === "servers" ? "server" : "sensor"}${updated === 1 ? "" : "s"}`;
      setMessage(threshold === null ? `${what} now use the default limit.` : `${what} now alert above ${String(threshold)}°C.`);
    } catch (err) { setError(toMessage(err)); }
    finally { setBusy(false); }
  }

  function onSubmit(e: SyntheticEvent) {
    const value = parseNumber(text);
    const problem = checkRange(value, FALLBACK_LIMITS, "Limit");
    if (problem) { e.preventDefault(); setError(problem); return; }
    void apply(e, value);
  }

  return (
    <section className="panel-block">
      <h3>Temperature limits</h3>
      <form className="edit" onSubmit={onSubmit}>
        <label>Devices
          <select value={kind} onChange={(e) => { setKind(e.target.value === "sensors" ? "sensors" : "servers"); setMessage(undefined); }}>
            <option value="servers">Servers</option>
            <option value="sensors">Room sensors</option>
          </select>
        </label>
        {kind === "servers"
          ? <ServerPicker legend="Servers" searchLabel="Search servers to set limits for" selected={servers} onToggle={(s) => { setServers((cur) => toggled(cur, s)); }} />
          : (
            <fieldset>
              <legend>Room sensors ({sensorIds.size} selected)</legend>
              <ul className="server-pick" aria-label="Sensors">
                {sensors.map((s) => (
                  <li key={s.sensor_id}>
                    <label>
                      <input type="checkbox" checked={sensorIds.has(s.sensor_id)} onChange={() => {
                        setSensorIds((cur) => { const n = new Set(cur); if (!n.delete(s.sensor_id)) n.add(s.sensor_id); return n; });
                      }} /> {s.location || s.sensor_id} <span className="muted">rack {s.rack}</span>
                    </label>
                  </li>
                ))}
              </ul>
            </fieldset>
          )}
        <label>Alert above (°C)
          <input type="number" step="0.5" value={text} onChange={(e) => { setText(e.target.value); }} />
        </label>
        {error && <p className="banner">{error}</p>}
        {message && <p className="all-clear">{message}</p>}
        <div className="button-row">
          <button type="submit" disabled={busy || ids.length === 0}>Set limit</button>
          <button type="button" disabled={busy || ids.length === 0} onClick={() => { void apply(null, null); }}>Use default</button>
        </div>
      </form>
    </section>
  );
}
