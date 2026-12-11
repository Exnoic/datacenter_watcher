import { apiFetch, errorMessage, getJson } from "../api";
import type { AlertSettings, AlertSettingsInput } from "../components/types";
import type {
  AdTemplate, AdTemplateInput, ConfigJobRequest, CredentialInput, Job, ServerHit, StoredCredential,
} from "./types";

const JSON_HEADERS = { "Content-Type": "application/json" };

function send<T>(method: string, url: string, body?: unknown): Promise<T> {
  return getJson<T>(url, {
    method,
    ...(body === undefined ? {} : { headers: JSON_HEADERS, body: JSON.stringify(body) }),
  });
}

/** DELETE endpoints answer 204 with no body, so they bypass the JSON helper's parse. */
async function remove(url: string): Promise<void> {
  const res = await apiFetch(url, { method: "DELETE" });
  if (!res.ok) throw new Error(await errorMessage(res, url));
}

export const listTemplates = () => getJson<AdTemplate[]>("/api/ad-templates");
export const createTemplate = (t: AdTemplateInput) => send<AdTemplate>("POST", "/api/ad-templates", t);
export const updateTemplate = (id: number, t: AdTemplateInput) => send<AdTemplate>("PUT", `/api/ad-templates/${String(id)}`, t);
export const deleteTemplate = (id: number) => remove(`/api/ad-templates/${String(id)}`);

export const listCredentials = () => getJson<StoredCredential[]>("/api/credentials");
export const createCredential = (c: CredentialInput) => send<StoredCredential>("POST", "/api/credentials", c);
export const deleteCredential = (id: number) => remove(`/api/credentials/${String(id)}`);
export const generatePassword = (length?: number) =>
  send<{ password: string }>("POST", "/api/credentials/generate-password", length === undefined ? {} : { length });

export const submitJobs = (req: ConfigJobRequest) => send<{ jobs: Job[] }>("POST", "/api/config-jobs", req);
export const JOBS_LIMIT = 50;
export const listJobs = () => getJson<Job[]>(`/api/config-jobs?limit=${String(JOBS_LIMIT)}`);

export const SEARCH_LIMIT = 25;
export const searchServers = (q: string, signal?: AbortSignal) =>
  getJson<{ items: ServerHit[]; has_more: boolean }>(
    `/api/config/servers?q=${encodeURIComponent(q)}&limit=${String(SEARCH_LIMIT)}`,
    signal ? { signal } : undefined);

export type DeviceKind = "servers" | "sensors";
/** `threshold: null` puts the devices back on the global default. */
export const setThresholds = (kind: DeviceKind, ids: string[], threshold: number | null) =>
  send<{ updated: number }>("PUT", `/api/${kind}/temp-threshold`, { ids, threshold });
export const getSettings = () => getJson<AlertSettings>("/api/settings");
export const saveSettings = (s: AlertSettingsInput) => send<AlertSettings>("PUT", "/api/settings", s);
