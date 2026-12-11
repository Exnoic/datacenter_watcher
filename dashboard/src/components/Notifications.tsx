import { useState } from "react";
import { apiFetch, errorMessage, toMessage } from "../api";
import type { Notification } from "./types";

const KIND_LABELS: Record<string, string> = {
  psu: "Power supply",
  redundancy: "Redundancy",
  health: "Server health",
  fan: "Fans",
  airflow: "Airflow",
};

// These alerts are raised and cleared by the poller, so they have no Resolve button.
const AUTO_MANAGED = new Set(Object.keys(KIND_LABELS));

export function Notifications({ notifications, onResolved }: {
  notifications: Notification[];
  onResolved: () => void;
}) {
  const [resolveError, setResolveError] = useState<string>();

  async function handleResolve(notifyKey: string) {
    try {
      const res = await apiFetch(`/api/notification/${encodeURIComponent(notifyKey)}/resolve`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
      });
      if (!res.ok) throw new Error(await errorMessage(res));
      setResolveError(undefined);
      onResolved();
    } catch (err) {
      setResolveError(toMessage(err));
    }
  }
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
      {resolveError && <p className="banner" role="alert">Could not resolve alert: {resolveError}</p>}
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
                  <button type="button" onClick={() => void handleResolve(n.key)}>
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
