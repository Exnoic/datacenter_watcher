import type { Notification } from "./types";
import { useCallback, useEffect, useState } from "react";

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

  const load = useCallback(async () => {
    try {
      const res = await fetch("/api/notifications");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setNotifications(await res.json());
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [])
  useEffect(() => {
    load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [load]);
  async function handleResolve (notify_key: string) {
    const res = await fetch(`/api/notification/${encodeURIComponent(notify_key)}/resolve`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
    })
    if (!res.ok) {
      const error = await res.json().catch(() => ({}));
      throw new Error(error.detail ?? `HTTP ${res.status}`);
    }
    await load();
  };
  if (error) return <p>Error: {error}</p>;
  if (notifications.length === 0) return <p>No active notifications</p>;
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
      <h2>Notifications</h2>
      {ordered.map(([kind, items]) => (
        <div key={kind}>
          <h3>{KIND_LABELS[kind] ?? kind} ({items.length})</h3>
          <ul>
            {items.map((n) => (
              <li key={n.id} className={`severity-${n.severity}`}>
                <span className="badge">{n.severity}</span>
                <span>{n.message}</span>
                {!AUTO_MANAGED.has(n.kind) && (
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
