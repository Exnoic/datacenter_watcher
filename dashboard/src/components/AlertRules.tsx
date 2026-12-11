import { useEffect, useState, type SyntheticEvent } from "react";
import { toMessage } from "../api";
import { getSettings, saveSettings } from "../config/configApi";
import { checkRange, parseNumber } from "../config/validation";
import type { AlertSettings } from "./types";

/** Global alert rules: the default temperature limit, the airflow rise, and which alert types are on. */
export function AlertRules() {
  const [saved, setSaved] = useState<AlertSettings>();
  const [loadError, setLoadError] = useState<string>();
  const [threshold, setThreshold] = useState("");
  const [rise, setRise] = useState("");
  const [margin, setMargin] = useState("");
  const [tempOn, setTempOn] = useState(true);
  const [airOn, setAirOn] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [message, setMessage] = useState<string>();

  function fill(s: AlertSettings) {
    setSaved(s);
    setThreshold(String(s.default_temp_threshold));
    setRise(String(s.airflow_rise_delta));
    setMargin(String(s.temp_clear_margin));
    setTempOn(s.temperature_enabled);
    setAirOn(s.airflow_enabled);
  }

  useEffect(() => {
    getSettings().then(fill, (e: unknown) => { setLoadError(toMessage(e)); });
  }, []);

  async function onSubmit(e: SyntheticEvent) {
    e.preventDefault();
    if (!saved) return;
    const limit = parseNumber(threshold);
    const delta = parseNumber(rise);
    const clear = parseNumber(margin);
    const problem = checkRange(limit, saved.limits.temp_threshold, "Default limit")
      ?? checkRange(clear, saved.limits.temp_clear_margin, "Clear margin")
      ?? checkRange(delta, saved.limits.airflow_rise_delta, "Airflow rise");
    if (problem || limit === null || delta === null || clear === null) { setError(problem); return; }
    setBusy(true);
    setError(undefined);
    setMessage(undefined);
    try {
      fill(await saveSettings({
        default_temp_threshold: limit, airflow_rise_delta: delta, temp_clear_margin: clear,
        temperature_enabled: tempOn, airflow_enabled: airOn,
      }));
      setMessage("Alert rules saved. They apply from the next poll.");
    } catch (err) { setError(toMessage(err)); }
    finally { setBusy(false); }
  }

  return (
    <section className="panel-block">
      <h3>Alert rules</h3>
      {loadError && <p className="banner">Cannot load alert rules: {loadError}</p>}
      {saved && (
        <form className="edit" onSubmit={(e) => void onSubmit(e)}>
          <label><input type="checkbox" checked={tempOn} onChange={(e) => { setTempOn(e.target.checked); }} /> High temperature alerts (servers and room sensors)</label>
          <label>Default limit (°C), used by every device without its own limit
            <input type="number" step="0.5" value={threshold} onChange={(e) => { setThreshold(e.target.value); }} />
          </label>
          <label>Clear margin (°C): an alert resolves once the reading is this far below its limit
            <input type="number" step="0.5" value={margin} onChange={(e) => { setMargin(e.target.value); }} />
          </label>
          <label><input type="checkbox" checked={airOn} onChange={(e) => { setAirOn(e.target.checked); }} /> Airflow blockage alerts</label>
          <label>Airflow alert when a sensor rises by (°C in one minute)
            <input type="number" step="0.5" value={rise} onChange={(e) => { setRise(e.target.value); }} />
          </label>
          <p className="muted">Turning an alert type off resolves its active alerts.</p>
          {error && <p className="banner">{error}</p>}
          {message && <p className="all-clear">{message}</p>}
          <button type="submit" disabled={busy}>Save alert rules</button>
        </form>
      )}
    </section>
  );
}
