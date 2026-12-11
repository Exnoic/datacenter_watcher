import { useState, type SyntheticEvent } from "react";
import { toMessage } from "../api";
import { setThresholds, type DeviceKind } from "../config/configApi";
import { FALLBACK_LIMITS, checkRange, parseNumber } from "../config/validation";
import type { AlertSettings } from "./types";

/** Sets or clears one device's own temperature alert limit. */
export function ThresholdForm({ kind, id, own, settings, onSaved }: {
  kind: DeviceKind;
  id: string;
  own: number | null;
  settings: AlertSettings | null;
  onSaved: () => void;
}) {
  const [text, setText] = useState(own === null ? "" : String(own));
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);
  const limits = settings?.limits.temp_threshold ?? FALLBACK_LIMITS;
  const def = settings?.default_temp_threshold;

  async function apply(threshold: number | null) {
    setSaving(true);
    setError(undefined);
    try {
      await setThresholds(kind, [id], threshold);
      if (threshold === null) setText("");
      onSaved();
    } catch (err) { setError(toMessage(err)); }
    finally { setSaving(false); }
  }

  function onSubmit(e: SyntheticEvent) {
    e.preventDefault();
    const value = parseNumber(text);
    // A blank field means "use the default".
    const problem = text.trim() === "" ? undefined : checkRange(value, limits, "Limit");
    if (problem) { setError(problem); return; }
    void apply(value);
  }

  return (
    <form className="edit" onSubmit={onSubmit}>
      <label>Alert above (°C)
        <input type="number" step="0.5" value={text} placeholder={def === undefined ? "default" : `${String(def)} (default)`}
          onChange={(e) => { setText(e.target.value); }} />
      </label>
      <p className="muted">
        {own === null ? "Uses the default limit." : `Own limit: ${String(own)}°C.`}
        {settings && !settings.temperature_enabled && " Temperature alerts are switched off."}
      </p>
      {error && <p className="banner">{error}</p>}
      <div className="button-row">
        <button type="submit" disabled={saving}>{saving ? "Saving…" : "Save limit"}</button>
        <button type="button" disabled={saving || own === null} onClick={() => { void apply(null); }}>Use default</button>
      </div>
    </form>
  );
}
