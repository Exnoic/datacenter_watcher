import { useState } from 'react';
import { ConfigPage } from './components/ConfigPage';
import { Dashboard } from './components/Dashboard';
import './App.css'

type View = "dashboard" | "config";

export default function App() {
  const [view, setView] = useState<View>("dashboard");
  return (
    <main>
      <h1>Datacenter Watcher</h1>
      <nav className="nav" aria-label="Main">
        <button type="button" aria-current={view === "dashboard" ? "page" : undefined}
          onClick={() => { setView("dashboard"); }}>Dashboard</button>
        <button type="button" aria-current={view === "config" ? "page" : undefined}
          onClick={() => { setView("config"); }}>Server configuration</button>
      </nav>
      {view === "dashboard" ? <Dashboard /> : <ConfigPage />}
    </main>
  );
}
