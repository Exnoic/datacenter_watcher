import { AuthGate } from './components/AuthGate';
import { ConfigPage } from './components/ConfigPage';
import { Dashboard } from './components/Dashboard';
import { SensorPage } from './components/SensorPage';
import { ServerPage } from './components/ServerPage';
import { routeHref, useRoute } from './route';
import './App.css'

export default function App() {
  const route = useRoute();
  return (
    <main>
      <h1>Datacenter Watcher</h1>
      <AuthGate>
        {(session, onLogout) => (
          <>
            <nav className="nav" aria-label="Main">
              <a href={routeHref({ page: "dashboard" })}
                aria-current={route.page === "dashboard" ? "page" : undefined}>Dashboard</a>
              <a href={routeHref({ page: "config" })}
                aria-current={route.page === "config" ? "page" : undefined}>Server configuration</a>
              <span className="muted nav-user">Signed in as {session.username}</span>
              <button type="button" onClick={onLogout}>Sign out</button>
            </nav>
            {route.page === "config" ? <ConfigPage />
              : route.page === "server" ? <ServerPage key={route.id} serial={route.id} />
              : route.page === "sensor" ? <SensorPage key={route.id} sensorId={route.id} />
              : <Dashboard />}
          </>
        )}
      </AuthGate>
    </main>
  );
}
