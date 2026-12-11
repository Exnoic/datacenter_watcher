import { useCallback, useEffect, useState } from "react";
import { toMessage } from "../api";
import { listJobs } from "./configApi";
import type { Job } from "./types";

export const POLL_MS = 2000;

export function isActive(job: Job): boolean {
  return job.status === "queued" || job.status === "running";
}

/** Loads jobs once, then polls while any job is queued or running. */
export function useJobs() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState<string>();
  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => { setTick((t) => t + 1); }, []);
  const active = jobs.some(isActive);

  useEffect(() => {
    let cancelled = false;
    listJobs().then(
      (next) => { if (!cancelled) { setJobs(next); setError(undefined); } },
      (err: unknown) => { if (!cancelled) setError(toMessage(err)); },
    );
    return () => { cancelled = true; };
  }, [tick]);

  useEffect(() => {
    if (!active) return;
    const id = setInterval(refresh, POLL_MS);
    return () => { clearInterval(id); };
  }, [active, refresh]);

  return { jobs, error, refresh };
}
