import { useCallback, useEffect, useState, type SyntheticEvent } from "react";
import { toMessage } from "../api";
import { listCredentials, listTemplates, submitJobs } from "../config/configApi";
import type { AdTemplate, ConfigJobRequest, CredentialChoice, ServerHit, StoredCredential } from "../config/types";
import { useJobs } from "../config/useJobs";
import { toggled } from "../config/selection";
import { validateNetwork } from "../config/validation";
import { AlertRules } from "./AlertRules";
import { CredentialStore } from "./CredentialStore";
import { JobList } from "./JobList";
import { ServerPicker } from "./ServerPicker";
import { TemplateManager } from "./TemplateManager";
import { ThresholdBulk } from "./ThresholdBulk";

type CredMode = "manual" | "stored";

export function ConfigPage() {
  const [templates, setTemplates] = useState<AdTemplate[]>([]);
  const [creds, setCreds] = useState<StoredCredential[]>([]);
  const [loadError, setLoadError] = useState<string>();
  const { jobs, error: jobsError, refresh: refreshJobs } = useJobs();

  const [selected, setSelected] = useState<ReadonlyMap<string, ServerHit>>(new Map());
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
    reloadCreds();
    reloadTemplates();
  }, [reloadCreds, reloadTemplates]);

  const netErrors = changeNet ? validateNetwork({ ip, gateway, netmask }) : [];
  const netNeedsSingle = changeNet && selected.size > 1;
  // The network confirmation only holds for the exact servers and values it was given for.
  const confirmKey = JSON.stringify([[...selected.keys()].sort(), ip.trim(), gateway.trim(), netmask.trim()]);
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
      const req: ConfigJobRequest = { server_serials: [...selected.keys()], credential };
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
        <ServerPicker legend="Servers" selected={selected} onToggle={(s) => { setSelected((cur) => toggled(cur, s)); }} />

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

      <AlertRules />

      <ThresholdBulk />

      <CredentialStore credentials={creds} onChanged={reloadCreds} />

      <TemplateManager templates={templates} onChanged={reloadTemplates} />

      <section className="panel-block">
        <h3>Jobs</h3>
        {jobsError && <p className="banner">Cannot load jobs: {jobsError}</p>}
        <JobList jobs={jobs} />
      </section>
    </section>
  );
}
