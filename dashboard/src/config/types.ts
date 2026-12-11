// Contract with the server-config backend (/api/credentials, /api/ad-templates, /api/config-jobs).

export type AdRole = "Administrator" | "Operator" | "ReadOnly";
export const AD_ROLES: readonly AdRole[] = ["Administrator", "Operator", "ReadOnly"];

export interface AdGroup { name: string; role: AdRole }

export interface AdTemplate { id: number; name: string; groups: AdGroup[] }
export interface AdTemplateInput { name: string; groups: AdGroup[] }

export interface StoredCredential { id: number; name: string; username: string; created_at: string }
export interface CredentialInput { name: string; username: string; password: string }

export type JobStatus = "queued" | "running" | "succeeded" | "failed";
export interface JobStep { name: string; status: JobStatus; error: string | null }
export interface Job {
  id: number;
  server_serial: string;
  status: JobStatus;
  steps: JobStep[];
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface NetworkSettings { ip: string; gateway: string; netmask: string }

export type CredentialChoice =
  | { credential_id: number }
  | { username: string; password: string };

export interface ConfigJobRequest {
  server_serials: string[];
  credential: CredentialChoice;
  ad_groups?: AdGroup[];
  network?: NetworkSettings;
}
