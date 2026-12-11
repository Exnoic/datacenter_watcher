import { useEffect, useState } from "react";
import { getJson, toMessage } from "./api";
import type { HistoryPoint } from "./components/types";

const REFRESH_MS = 30000;

export interface History {
  points: HistoryPoint[];
  /** Epoch ms of the fetch; the right edge of the chart. */
  asOf: number;
  loading: boolean;
  error: string | undefined;
}

/** Temperature history for one server or sensor over the last `minutes`, refreshed every 30 s. */
export function useTemperatureHistory(kind: "servers" | "sensors", id: string, minutes: number): History {
  const [state, setState] = useState<History>({ points: [], asOf: 0, loading: true, error: undefined });

  useEffect(() => {
    let cancelled = false;
    setState({ points: [], asOf: 0, loading: true, error: undefined });
    async function load() {
      try {
        const points = await getJson<HistoryPoint[]>(
          `/api/${kind}/${encodeURIComponent(id)}/history?minutes=${String(minutes)}`);
        if (!cancelled) setState({ points, asOf: Date.now(), loading: false, error: undefined });
      } catch (err) {
        // Keep the last good points on screen and say why they may be stale.
        if (!cancelled) setState((cur) => ({ ...cur, loading: false, error: toMessage(err) }));
      }
    }
    void load();
    const timer = setInterval(() => void load(), REFRESH_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [kind, id, minutes]);

  return state;
}
