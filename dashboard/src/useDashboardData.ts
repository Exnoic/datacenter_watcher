import { useEffect, useState } from "react";
import { getJson, toMessage } from "./api";
import type { AlertSettings, LatestTemperatures, Notification, Sensor, Server } from "./components/types";

const POLL_MS = 5000;

/** Servers, sensors, latest temperatures and active alerts, refreshed every few seconds. `loaded` turns true after the first successful fetch. */
export function useDashboardData() {
  const [servers, setServers] = useState<Server[]>([]);
  const [sensors, setSensors] = useState<Sensor[]>([]);
  const [temps, setTemps] = useState<LatestTemperatures>({ servers: [], sensors: [] });
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [settings, setSettings] = useState<AlertSettings | null>(null);
  const [tick, setTick] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [s, se, t, n, cfg] = await Promise.all([
          getJson<Server[]>("/api/servers"),
          getJson<Sensor[]>("/api/sensors"),
          getJson<LatestTemperatures>("/api/temperatures/latest"),
          getJson<Notification[]>("/api/notifications"),
          // Only decorates charts: a failure here must not blank the dashboard.
          getJson<AlertSettings>("/api/settings").catch(() => null),
        ]);
        if (cancelled) return;
        setServers(s);
        setSensors(se);
        setTemps(t);
        setNotifications(n);
        setSettings(cfg);
        setError(null);
        setLoaded(true);
      } catch (err) {
        if (!cancelled) setError(toMessage(err));
      }
    }
    void load();
    const id = setInterval(() => void load(), POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [tick]);

  /** Refetch now, e.g. after resolving an alert. */
  const refresh = () => {
    setTick((n) => n + 1);
  };

  return { servers, sensors, temps, notifications, settings, error, loaded, refresh };
}
