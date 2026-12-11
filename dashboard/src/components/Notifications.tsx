import type { Notification } from "./types";
import { useEffect, useState } from "react";

const KIND_LABELS: Record<string, string> = {
  psu: "Power supply",
  redundancy: "Redundancy",
  health: "Server health",
  fan: "Fans",
  airflow: "Airflow",
};

// These alerts are raised and cleared by the poller, so they have no Resolve button.
const AUTO_MANAGED = new Set(Object.keys(KIND_LABELS));

export function Notifications() {
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [tick, setTick] = useState(0);
  const reload = () => setTick((t) => t + 1);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const res = await fetch("/api/notifications");
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (cancelled) return;
        setNotifications(data);
        setError(null);
      } catch (err) {
        if (!cancelled) setError((err as Error).message);
      }
    }
    load();
    const id = setInterval(load, 5000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [tick]);
  async function handleResolve (notify_key: string) {
    const res = await fetch(`/api/notification/${encodeURIComponent(notify_key)}/resolve`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
    })
    if (!res.ok) {
      const error = await res.json().catch(() => ({}));
      throw new Error(error.detail ?? `HTTP ${res.status}`);
    }
    reload();
  };
  if (error) return <p>Error: {error}</p>;
  if (notifications.length === 0) return <p className="all-clear">All clear: no active alerts</p>;
  const groups = new Map<string, Notification[]>();
  for (const n of notifications) {
    groups.set(n.kind, [...(groups.get(n.kind) ?? []), n]);
  }
  const ordered = [...groups.entries()].sort(([, a], [, b]) => {
    const rank = (l: Notification[]) => (l.some((n) => n.severity === "critical") ? 0 : 1);
    return rank(a) - rank(b);
  });
  return (
    <section className="notifications">
      <h2>Active alerts</h2>
      {ordered.map(([kind, items]) => (
        <div key={kind}>
          <h3>{KIND_LABELS[kind] ?? kind} ({items.length})</h3>
          <ul>
            {items.map((n) => (
              <li key={n.id} className={`severity-${n.severity}`}>
                <span className="badge">{n.severity}</span>
                <span>{n.message}</span>
                {AUTO_MANAGED.has(n.kind) ? (
                  <span className="auto-clear">clears itself on recovery</span>
                ) : (
                  <button type="button" onClick={() => handleResolve(n.key)}>
                    Resolve
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}
