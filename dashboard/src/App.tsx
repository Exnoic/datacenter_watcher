import { useState } from 'react';
import { AuthGate } from './components/AuthGate';
import { ConfigPage } from './components/ConfigPage';
import { Dashboard } from './components/Dashboard';
import './App.css'

type View = "dashboard" | "config";

export default function App() {
  const [view, setView] = useState<View>("dashboard");
  return (
    <main>
      <h1>Datacenter Watcher</h1>
      <AuthGate>
        {(session, onLogout) => (
          <>
            <nav className="nav" aria-label="Main">
              <button type="button" aria-current={view === "dashboard" ? "page" : undefined}
                onClick={() => { setView("dashboard"); }}>Dashboard</button>
              <button type="button" aria-current={view === "config" ? "page" : undefined}
                onClick={() => { setView("config"); }}>Server configuration</button>
              <span className="muted nav-user">Signed in as {session.username}</span>
              <button type="button" onClick={onLogout}>Sign out</button>
            </nav>
            {view === "dashboard" ? <Dashboard /> : <ConfigPage />}
          </>
        )}
      </AuthGate>
    </main>
  );
}
