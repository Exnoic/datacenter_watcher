import { useState, type SyntheticEvent } from "react";
import { toMessage } from "../api";
import { createCredential, deleteCredential, generatePassword } from "../config/configApi";
import type { StoredCredential } from "../config/types";

interface Props { credentials: StoredCredential[]; onChanged: () => void }

/** Store a BMC login (encrypted by the backend, never shown again) and delete stored logins. */
export function CredentialStore({ credentials, onChanged }: Props) {
  const [name, setName] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<number>();
  const [error, setError] = useState<string>();

  async function onGenerate() {
    try { setPassword((await generatePassword()).password); setShowPw(true); }
    catch (e) { setError(toMessage(e)); }
  }

  async function save(e: SyntheticEvent) {
    e.preventDefault();
    if (!name.trim() || !username.trim() || !password) { setError("Name, username and password are required."); return; }
    try {
      await createCredential({ name: name.trim(), username: username.trim(), password });
      setName(""); setUsername(""); setPassword(""); setShowPw(false); setError(undefined);
      onChanged();
    } catch (err) { setError(toMessage(err)); }
  }

  async function remove(c: StoredCredential) {
    try { await deleteCredential(c.id); setConfirmDelete(undefined); setError(undefined); onChanged(); }
    catch (err) { setError(toMessage(err)); }
  }

  return (
    <section className="panel-block">
      <h3>Credential store</h3>
      <p className="muted">Stored BMC logins are encrypted by the backend and can be picked above instead of typing them. Jobs never change a BMC password: a generated password is only stored here, so set the same password on the BMC itself.</p>
      <ul>
        {credentials.map((c) => (
          <li key={c.id} className="row-inline">
            <span>{c.name} <span className="muted">({c.username})</span></span>
            {confirmDelete === c.id ? (
              <span>
                <button type="button" onClick={() => void remove(c)}>Confirm delete {c.name}</button>{" "}
                <button type="button" onClick={() => { setConfirmDelete(undefined); }}>Keep {c.name}</button>
              </span>
            ) : (
              <button type="button" onClick={() => { setConfirmDelete(c.id); }}>Delete {c.name}</button>
            )}
          </li>
        ))}
      </ul>
      <form className="edit" onSubmit={(e) => void save(e)}>
        <label>Credential name<input value={name} onChange={(e) => { setName(e.target.value); }} /></label>
        <label>BMC username to store<input value={username} autoComplete="off" onChange={(e) => { setUsername(e.target.value); }} /></label>
        <label>BMC password to store
          <input type={showPw ? "text" : "password"} value={password} autoComplete="new-password"
            onChange={(e) => { setPassword(e.target.value); }} />
        </label>
        <div className="row-inline">
          <button type="button" onClick={() => void onGenerate()}>Generate strong password</button>
          <label><input type="checkbox" checked={showPw} onChange={(e) => { setShowPw(e.target.checked); }} /> Show password</label>
        </div>
        {error && <p className="banner">{error}</p>}
        <button type="submit">Save credential</button>
      </form>
    </section>
  );
}
