import { useCallback, useEffect, useState } from "react";
import type { LatestTemperatures, Sensor, Server } from "./components/types";

const POLL_MS = 5000;

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return res.json();
}

/** Servers, standalone sensors and their latest temperatures, refreshed every few seconds. */
export function useDashboardData() {
  const [servers, setServers] = useState<Server[]>([]);
  const [sensors, setSensors] = useState<Sensor[]>([]);
  const [temps, setTemps] = useState<LatestTemperatures>({ servers: [], sensors: [] });
  const [error, setError] = useState<string | null>(null);

  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => setTick((n) => n + 1), []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [s, se, t] = await Promise.all([
          getJson<Server[]>("/api/servers"),
          getJson<Sensor[]>("/api/sensors"),
          getJson<LatestTemperatures>("/api/temperatures/latest"),
        ]);
        if (cancelled) return;
        setServers(s);
        setSensors(se);
        setTemps(t);
        setError(null);
      } catch (err) {
        if (!cancelled) setError((err as Error).message);
      }
    }
    load();
    const id = setInterval(load, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [tick]);

  return { servers, sensors, temps, error, refresh };
}
