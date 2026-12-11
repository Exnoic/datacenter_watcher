import { useCallback, useEffect, useState } from "react";
import { toMessage } from "../api";
import { listJobs } from "./configApi";
import type { Job } from "./types";

export const POLL_MS = 2000;

export function isActive(job: Job): boolean {
  return job.status === "queued" || job.status === "running";
}

/**
 * Loads jobs, then keeps polling while any is queued or running. The next poll is
 * scheduled only after the current request settles, so a slow backend is never starved
 * by overlapping requests being cancelled.
 */
export function useJobs() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState<string>();
  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => { setTick((t) => t + 1); }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let polling = false;
    const load = () => {
      listJobs().then(
        (next) => {
          if (cancelled) return;
          setJobs(next);
          setError(undefined);
          polling = next.some(isActive);
          if (polling) timer = setTimeout(load, POLL_MS);
        },
        (err: unknown) => {
          if (cancelled) return;
          setError(toMessage(err));
          if (polling) timer = setTimeout(load, POLL_MS);
        },
      );
    };
    load();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [tick]);

  return { jobs, error, refresh };
}
