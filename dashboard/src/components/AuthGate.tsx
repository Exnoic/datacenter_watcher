import { useEffect, useState, type ReactNode, type SyntheticEvent } from "react";
import { onUnauthorized, toMessage } from "../api";
import { currentSession, login, logout, type Session } from "../auth/authApi";

type State = { kind: "loading" } | { kind: "anonymous"; notice?: string } | { kind: "error"; message: string } | { kind: "signed-in"; session: Session };

/** Shows the app only with a valid session; any 401 from the API drops back to the login form. */
export function AuthGate({ children }: { children: (session: Session, onLogout: () => void) => ReactNode }) {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    currentSession().then(
      (session) => { if (!cancelled) setState(session ? { kind: "signed-in", session } : { kind: "anonymous" }); },
      (err: unknown) => { if (!cancelled) setState({ kind: "error", message: toMessage(err) }); },
    );
    const off = onUnauthorized(() => { setState({ kind: "anonymous", notice: "Your session has ended. Please sign in again." }); });
    return () => { cancelled = true; off(); };
  }, [attempt]);

  if (state.kind === "loading") return <p className="muted">Loading…</p>;
  if (state.kind === "error") {
    return (
      <div>
        <p className="banner">Cannot reach the API: {state.message}</p>
        <button type="button" onClick={() => { setState({ kind: "loading" }); setAttempt((n) => n + 1); }}>Retry</button>
      </div>
    );
  }
  if (state.kind === "anonymous") {
    return <LoginForm notice={state.notice} onSignedIn={(session) => { setState({ kind: "signed-in", session }); }} />;
  }
  const onLogout = () => {
    logout().then(
      () => { setState({ kind: "anonymous" }); },
      (err: unknown) => {
        setState({ kind: "anonymous", notice: `Sign-out failed (${toMessage(err)}). Your session may still be active on the server.` });
      },
    );
  };
  return <>{children(state.session, onLogout)}</>;
}

function LoginForm({ notice, onSignedIn }: { notice?: string | undefined; onSignedIn: (s: Session) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function submit(e: SyntheticEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try { onSignedIn(await login(username.trim(), password)); }
    catch (err) { setError(toMessage(err)); setPassword(""); }
    finally { setBusy(false); }
  }

  return (
    <form className="edit login" onSubmit={(e) => void submit(e)}>
      <h2>Sign in</h2>
      {notice && <p className="muted">{notice}</p>}
      <label>Username
        <input value={username} autoComplete="username" onChange={(e) => { setUsername(e.target.value); }} />
      </label>
      <label>Password
        <input type="password" value={password} autoComplete="current-password" onChange={(e) => { setPassword(e.target.value); }} />
      </label>
      {error && <p className="banner">{error}</p>}
      <button type="submit" disabled={busy || !username.trim() || !password}>Sign in</button>
    </form>
  );
}
