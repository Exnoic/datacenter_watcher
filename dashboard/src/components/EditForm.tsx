import { useState } from "react";
import { apiFetch, errorMessage, toMessage } from "../api";

interface Placement { rack: number; position: number; zone: number }

/** Edits a server's name or a sensor's label plus its rack placement via PATCH. */
export function EditForm({ url, nameField, name: initialName, placement: initial, onSaved }: {
  url: string;
  nameField: "name" | "location";
  name: string;
  placement: Placement;
  onSaved: () => void;
}) {
  const [name, setName] = useState(initialName);
  const [rack, setRack] = useState(String(initial.rack));
  const [position, setPosition] = useState(String(initial.position + 1)); // shown as U1-based
  const [zone, setZone] = useState(String(initial.zone));
  const [error, setError] = useState<string>();
  const [saving, setSaving] = useState(false);

  async function save(e: React.SyntheticEvent) {
    e.preventDefault();
    setSaving(true);
    setError(undefined);
    try {
      const res = await apiFetch(url, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          [nameField]: name.trim(),
          rack: Number(rack),
          position: Number(position) - 1,
          zone: Number(zone),
        }),
      });
      if (!res.ok) {
        throw new Error(await errorMessage(res));
      }
      onSaved();
    } catch (err) {
      setError(toMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="edit" onSubmit={(e) => void save(e)}>
      <label>Name
        <input value={name} onChange={(e) => { setName(e.target.value); }} maxLength={100} required />
      </label>
      <div className="edit-grid">
        <label>Rack
          <input type="number" min={0} value={rack} onChange={(e) => { setRack(e.target.value); }} required />
        </label>
        <label>Slot (U)
          <input type="number" min={1} value={position} onChange={(e) => { setPosition(e.target.value); }} required />
        </label>
        <label>Zone
          <input type="number" min={0} value={zone} onChange={(e) => { setZone(e.target.value); }} required />
        </label>
      </div>
      {error && <p className="banner">{error}</p>}
      <button type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</button>
    </form>
  );
}
