import { useState, type SyntheticEvent } from "react";
import { toMessage } from "../api";
import { createTemplate, deleteTemplate, updateTemplate } from "../config/configApi";
import { AD_ROLES, type AdGroup, type AdRole, type AdTemplate } from "../config/types";

interface Props { templates: AdTemplate[]; onChanged: () => void }

const EMPTY_GROUP: AdGroup = { name: "", role: "ReadOnly" };

function isRole(v: string): v is AdRole {
  return AD_ROLES.some((r) => r === v);
}

export function TemplateManager({ templates, onChanged }: Props) {
  const [editing, setEditing] = useState<AdTemplate | "new">();
  const [name, setName] = useState("");
  const [groups, setGroups] = useState<AdGroup[]>([EMPTY_GROUP]);
  const [error, setError] = useState<string>();
  const [confirmDelete, setConfirmDelete] = useState<number>();

  function start(t: AdTemplate | "new") {
    setEditing(t);
    setName(t === "new" ? "" : t.name);
    setGroups(t === "new" || !t.groups.length ? [EMPTY_GROUP] : t.groups);
    setError(undefined);
  }

  async function save(e: SyntheticEvent) {
    e.preventDefault();
    const clean = groups.map((g) => ({ ...g, name: g.name.trim() })).filter((g) => g.name);
    if (!name.trim() || !clean.length) { setError("A template needs a name and at least one group."); return; }
    try {
      const body = { name: name.trim(), groups: clean };
      if (editing === "new") await createTemplate(body);
      else if (editing) await updateTemplate(editing.id, body);
      setEditing(undefined);
      onChanged();
    } catch (err) { setError(toMessage(err)); }
  }

  async function remove(t: AdTemplate) {
    try { await deleteTemplate(t.id); setConfirmDelete(undefined); onChanged(); } catch (err) { setError(toMessage(err)); }
  }

  const setGroup = (i: number, patch: Partial<AdGroup>) => {
    setGroups((gs) => gs.map((g, j) => (j === i ? { ...g, ...patch } : g)));
  };

  return (
    <section className="panel-block">
      <h3>AD group templates</h3>
      <ul>
        {templates.map((t) => (
          <li key={t.id} className="row-inline">
            <span>{t.name} <span className="muted">({t.groups.length} groups)</span></span>
            <span>
              <button type="button" onClick={() => { start(t); }}>Edit {t.name}</button>{" "}
              {confirmDelete === t.id ? (
                <>
                  <button type="button" onClick={() => void remove(t)}>Confirm delete {t.name}</button>{" "}
                  <button type="button" onClick={() => { setConfirmDelete(undefined); }}>Keep {t.name}</button>
                </>
              ) : (
                <button type="button" onClick={() => { setConfirmDelete(t.id); }}>Delete {t.name}</button>
              )}
            </span>
          </li>
        ))}
      </ul>
      {!editing && <button type="button" onClick={() => { start("new"); }}>New template</button>}
      {editing && (
        <form className="edit" onSubmit={(e) => void save(e)}>
          <label>Template name
            <input value={name} onChange={(e) => { setName(e.target.value); }} />
          </label>
          {groups.map((g, i) => (
            <div className="edit-grid" key={i}>
              <label>AD group {i + 1}
                <input value={g.name} onChange={(e) => { setGroup(i, { name: e.target.value }); }} />
              </label>
              <label>Role {i + 1}
                <select value={g.role} onChange={(e) => { if (isRole(e.target.value)) setGroup(i, { role: e.target.value }); }}>
                  {AD_ROLES.map((r) => <option key={r}>{r}</option>)}
                </select>
              </label>
              <button type="button" onClick={() => { setGroups((gs) => gs.filter((_, j) => j !== i)); }}>Remove group {i + 1}</button>
            </div>
          ))}
          <button type="button" onClick={() => { setGroups((gs) => [...gs, EMPTY_GROUP]); }}>Add group</button>
          {error && <p className="banner">{error}</p>}
          <div className="row-inline">
            <button type="submit">Save template</button>
            <button type="button" onClick={() => { setEditing(undefined); }}>Cancel</button>
          </div>
        </form>
      )}
      {!editing && error && <p className="banner">{error}</p>}
    </section>
  );
}
