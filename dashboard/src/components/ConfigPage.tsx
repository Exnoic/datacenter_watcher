import { useCallback, useEffect, useState, type SyntheticEvent } from "react";
import { getJson, toMessage } from "../api";
import { listCredentials, listTemplates, submitJobs } from "../config/configApi";
import type { AdTemplate, ConfigJobRequest, CredentialChoice, StoredCredential } from "../config/types";
import { useJobs } from "../config/useJobs";
import { validateNetwork } from "../config/validation";
import { CredentialStore } from "./CredentialStore";
import { JobList } from "./JobList";
import { TemplateManager } from "./TemplateManager";
import type { Server } from "./types";

type CredMode = "manual" | "stored";

export function ConfigPage() {
  const [servers, setServers] = useState<Server[]>([]);
  const [templates, setTemplates] = useState<AdTemplate[]>([]);
  const [creds, setCreds] = useState<StoredCredential[]>([]);
  const [loadError, setLoadError] = useState<string>();
  const { jobs, error: jobsError, refresh: refreshJobs } = useJobs();

  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [credMode, setCredMode] = useState<CredMode>("manual");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [credId, setCredId] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [changeNet, setChangeNet] = useState(false);
  const [ip, setIp] = useState("");
  const [gateway, setGateway] = useState("");
  const [netmask, setNetmask] = useState("");
  const [confirmedKey, setConfirmedKey] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();
  const [error, setError] = useState<string>();

  const reloadTemplates = useCallback(() => {
    listTemplates().then(setTemplates, (e: unknown) => { setLoadError(toMessage(e)); });
  }, []);

  const reloadCreds = useCallback(() => {
    listCredentials().then(setCreds, (e: unknown) => { setLoadError(toMessage(e)); });
  }, []);

  useEffect(() => {
    getJson<Server[]>("/api/servers").then(setServers, (e: unknown) => { setLoadError(toMessage(e)); });
    reloadCreds();
    reloadTemplates();
  }, [reloadCreds, reloadTemplates]);

  const visible = servers.filter((s) => s.name.toLowerCase().includes(filter.trim().toLowerCase()));
  const toggle = (serial: string) => {
    setSelected((cur) => {
      const next = new Set(cur);
      if (!next.delete(serial)) next.add(serial);
      return next;
    });
  };
  const selectedServers = servers.filter((s) => selected.has(s.serial_number));
  const nameFor = (serial: string) => servers.find((s) => s.serial_number === serial)?.name ?? serial;

  const netErrors = changeNet ? validateNetwork({ ip, gateway, netmask }) : [];
  const netNeedsSingle = changeNet && selected.size > 1;
  // The network confirmation only holds for the exact servers and values it was given for.
  const confirmKey = JSON.stringify([[...selected].sort(), ip.trim(), gateway.trim(), netmask.trim()]);
  const confirmed = confirmedKey === confirmKey;
  const template = templates.find((t) => String(t.id) === templateId);
  const credentialReady = credMode === "stored" ? credId !== "" : username.trim() !== "" && password !== "";
  const canSubmit = !busy && selected.size > 0 && credentialReady && !netNeedsSingle && netErrors.length === 0
    && (template !== undefined || changeNet) && (!changeNet || confirmed);

  async function onSubmit(e: SyntheticEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    setMessage(undefined);
    try {
      let credential: CredentialChoice;
      if (credMode === "stored") credential = { credential_id: Number(credId) };
      else credential = { username: username.trim(), password };
      const req: ConfigJobRequest = { server_serials: [...selected], credential };
      if (template) req.ad_groups = template.groups;
      if (changeNet) req.network = { ip: ip.trim(), gateway: gateway.trim(), netmask: netmask.trim() };
      const { jobs: created } = await submitJobs(req);
      setMessage(`Submitted ${String(created.length)} ${created.length === 1 ? "job" : "jobs"}.`);
      setPassword("");
      setConfirmedKey(undefined);
      refreshJobs();
    } catch (err) { setError(toMessage(err)); }
    finally { setBusy(false); }
  }

  return (
    <section className="config-page">
      <h2>Server configuration</h2>
      {loadError && <p className="banner">Cannot load data: {loadError}</p>}
      <form className="edit" onSubmit={(e) => void onSubmit(e)}>
        <fieldset>
          <legend>Servers ({selected.size} selected)</legend>
          <label>Search servers by name
            <input value={filter} onChange={(e) => { setFilter(e.target.value); }} />
          </label>
          <ul className="server-pick">
            {visible.map((s) => (
              <li key={s.serial_number}>
                <label>
                  <input type="checkbox" checked={selected.has(s.serial_number)}
                    onChange={() => { toggle(s.serial_number); }} /> {s.name} <span className="muted">{s.ip}</span>
                </label>
              </li>
            ))}
          </ul>
          <p>Selected: {selectedServers.length ? selectedServers.map((s) => s.name).join(", ") : "none"}</p>
        </fieldset>

        <fieldset>
          <legend>BMC login</legend>
          <p className="muted">The login the job uses to connect to each BMC. It does not change any BMC password.</p>
          <label htmlFor="cred-source">Credential source</label>
          <select id="cred-source" value={credMode} onChange={(e) => { setCredMode(e.target.value === "stored" ? "stored" : "manual"); }}>
              <option value="manual">Enter username and password</option>
              <option value="stored">Use stored credential</option>
          </select>
          {credMode === "stored" ? (
            <label>Stored credential
              <select value={credId} onChange={(e) => { setCredId(e.target.value); }}>
                <option value="">Select…</option>
                {creds.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.username})</option>)}
              </select>
            </label>
          ) : (
            <>
              <label>Username
                <input value={username} autoComplete="off" onChange={(e) => { setUsername(e.target.value); }} />
              </label>
              <label>Password
                <input type="password" value={password} autoComplete="off"
                  onChange={(e) => { setPassword(e.target.value); }} />
              </label>
            </>
          )}
        </fieldset>

        <fieldset>
          <legend>Access rights</legend>
          <label>AD group template
            <select value={templateId} onChange={(e) => { setTemplateId(e.target.value); }}>
              <option value="">None</option>
              {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
          {template && <p className="muted">{template.groups.map((g) => `${g.name} (${g.role})`).join(", ")}</p>}
        </fieldset>

        <fieldset>
          <legend>Network</legend>
          <label><input type="checkbox" checked={changeNet} onChange={(e) => { setChangeNet(e.target.checked); }} /> Change IP, gateway and netmask</label>
          {changeNet && (
            <>
              <p className="banner">
                Warning: changing the network settings can make the server unreachable if they are wrong,
                and it may need physical access to recover. Applies to one server at a time.
              </p>
              <div className="edit-grid">
                <label>IP address<input value={ip} onChange={(e) => { setIp(e.target.value); }} /></label>
                <label>Gateway<input value={gateway} onChange={(e) => { setGateway(e.target.value); }} /></label>
                <label>Netmask<input value={netmask} onChange={(e) => { setNetmask(e.target.value); }} /></label>
              </div>
              {netNeedsSingle && <p className="banner">Select exactly one server to change its network settings.</p>}
              {(ip || gateway || netmask) && netErrors.map((m) => <p key={m} className="banner">{m}</p>)}
              <label><input type="checkbox" checked={confirmed} onChange={(e) => { setConfirmedKey(e.target.checked ? confirmKey : undefined); }} /> I understand the server may become unreachable</label>
            </>
          )}
        </fieldset>

        {error && <p className="banner">{error}</p>}
        {message && <p className="all-clear">{message}</p>}
        <button type="submit" disabled={!canSubmit}>Apply configuration</button>
      </form>

      <CredentialStore credentials={creds} onChanged={reloadCreds} />

      <TemplateManager templates={templates} onChanged={reloadTemplates} />

      <section className="panel-block">
        <h3>Jobs</h3>
        {jobsError && <p className="banner">Cannot load jobs: {jobsError}</p>}
        <JobList jobs={jobs} nameFor={nameFor} />
      </section>
    </section>
  );
}
