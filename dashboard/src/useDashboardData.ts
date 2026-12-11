import { useEffect, useState } from "react";
import type { LatestTemperatures, Notification, Sensor, Server } from "./components/types";

const POLL_MS = 5000;

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return res.json();
}

/** Servers, sensors, latest temperatures and active alerts, refreshed every few seconds. */
export function useDashboardData() {
  const [servers, setServers] = useState<Server[]>([]);
  const [sensors, setSensors] = useState<Sensor[]>([]);
  const [temps, setTemps] = useState<LatestTemperatures>({ servers: [], sensors: [] });
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [tick, setTick] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [s, se, t, n] = await Promise.all([
          getJson<Server[]>("/api/servers"),
          getJson<Sensor[]>("/api/sensors"),
          getJson<LatestTemperatures>("/api/temperatures/latest"),
          getJson<Notification[]>("/api/notifications"),
        ]);
        if (cancelled) return;
        setServers(s);
        setSensors(se);
        setTemps(t);
        setNotifications(n);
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

  /** Refetch now, e.g. after resolving an alert. */
  const refresh = () => setTick((n) => n + 1);

  return { servers, sensors, temps, notifications, error, refresh };
}
