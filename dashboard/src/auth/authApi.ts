import { errorMessage } from "../api";

export interface Session { username: string }

/** Login and logout use raw `fetch`: a 401 here means "wrong password", not "session expired". */
export async function login(username: string, password: string): Promise<Session> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) throw new Error(res.status === 401 ? "Wrong username or password." : await errorMessage(res));
  return (await res.json()) as Session;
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

