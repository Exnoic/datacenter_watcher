/**
 * The single place where untyped JSON from the backend enters the app.
 * `Response.json()` returns `any`; it is narrowed here once, so the rest of the
 * code never touches `any`. The type argument is the caller's claim about the
 * endpoint's shape (mirrors the backend models in ./components/types.ts).
 */
export async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(url, init);
  if (!res.ok) throw new Error(await errorMessage(res, url));
  return (await res.json()) as T;
}

/** Best-effort message for a failed response: FastAPI `detail` (string or validation list), then `error`, then the status. */
export async function errorMessage(res: Response, label?: string): Promise<string> {
  const body: unknown = await res.json().catch(() => null);
  if (typeof body === "object" && body !== null) {
    const { detail, error } = body as { detail?: unknown; error?: unknown };
    if (typeof detail === "string") return detail;
    // FastAPI validation errors: [{ msg: "..." }, ...]
    if (Array.isArray(detail)) {
      const msgs = (detail as unknown[]).flatMap((d) =>
        typeof d === "object" && d !== null && "msg" in d && typeof d.msg === "string" ? [d.msg] : [],
      );
      if (msgs.length) return msgs.join("; ");
    }
    if (typeof error === "string") return error;
  }
  return `${label ? `${label}: ` : ""}HTTP ${res.status}`;
}

/** `catch` clauses give `unknown`; turn it into a displayable message. */
export function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

type Listener = () => void;
const unauthorizedListeners = new Set<Listener>();

/** Called when any API request is answered 401 (session expired or never started). Returns an unsubscribe function. */
export function onUnauthorized(listener: Listener): () => void {
  unauthorizedListeners.add(listener);
  return () => { unauthorizedListeners.delete(listener); };
}

/** `fetch` for /api calls: a 401 sends the user back to the login screen. All API calls go through here. */
export async function apiFetch(url: string, init?: RequestInit): Promise<Response> {
  const res = await fetch(url, init);
  if (res.status === 401) unauthorizedListeners.forEach((l) => { l(); });
  return res;
}
