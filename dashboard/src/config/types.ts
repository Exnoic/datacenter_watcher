// Contract with the server-config backend (/api/credentials, /api/ad-templates, /api/config-jobs).

export type AdRole = "Administrator" | "Operator" | "ReadOnly";
export const AD_ROLES: readonly AdRole[] = ["Administrator", "Operator", "ReadOnly"];

export interface AdGroup { name: string; role: AdRole }

export interface AdTemplate { id: number; name: string; groups: AdGroup[] }
export interface AdTemplateInput { name: string; groups: AdGroup[] }

export interface StoredCredential { id: number; name: string; username: string; created_at: string }
export interface CredentialInput { name: string; username: string; password: string }

export type JobStatus = "queued" | "running" | "succeeded" | "failed";
export type StepStatus = "pending" | "running" | "succeeded" | "failed";
export interface JobStep { name: string; status: StepStatus; error: string | null }
export interface Job {
  id: string;
  server_serial: string;
  server_name: string;
  status: JobStatus;
  steps: JobStep[];
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface NetworkSettings { ip: string; gateway: string; netmask: string }

/**
 * The account the job LOGS IN to each BMC with (stored, or typed once and kept in memory only).
 * It is not a new password to set: jobs never change BMC account passwords.
 */
export type CredentialChoice =
  | { credential_id: number }
  | { username: string; password: string };

export interface ConfigJobRequest {
  server_serials: string[];
  credential: CredentialChoice;
  ad_groups?: AdGroup[];
  network?: NetworkSettings;
}

/** A server as the picker shows it: just what is needed to choose it. */
export interface ServerHit { serial_number: string; name: string; ip: string }

/** Servers picked on the config page, kept whole so they stay visible whatever a search shows. */
export type Selection = ReadonlyMap<string, ServerHit>;
