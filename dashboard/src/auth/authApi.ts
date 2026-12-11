import { errorMessage } from "../api";

export interface Session { username: string }

/** Login and logout use raw `fetch`: a 401 here means "wrong password", not "session expired". */
export async function login(username: string, password: string): Promise<Session> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (res.status === 401) throw new Error("Wrong username or password.");
  if (!res.ok) throw new Error(`${await errorMessage(res)}${retryHint(res)}`);
  return (await res.json()) as Session;
}

/** " Try again in N seconds." for 429/503 answers carrying a numeric Retry-After header. */
function retryHint(res: Response): string {
  const seconds = Number(res.headers.get("Retry-After"));
  if ((res.status !== 429 && res.status !== 503) || !Number.isFinite(seconds) || seconds <= 0) return "";
  return ` Try again in ${String(Math.ceil(seconds))} ${Math.ceil(seconds) === 1 ? "second" : "seconds"}.`;
}

export async function logout(): Promise<void> {
  const res = await fetch("/api/auth/logout", { method: "POST" });
  if (!res.ok) throw new Error(await errorMessage(res));
}

/** The current session, or `undefined` when nobody is logged in. */
export async function currentSession(): Promise<Session | undefined> {
  const res = await fetch("/api/auth/me");
  if (res.status === 401) return undefined;
  if (!res.ok) throw new Error(await errorMessage(res));
  return (await res.json()) as Session;
}
