import { routeHref } from "../route";

/** Shared frame of the server and sensor pages: back link, title, and a not-found state. */
export function DetailLayout({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <section className="detail">
      <a className="back" href={routeHref({ page: "dashboard" })}>← Back to rack</a>
      <header className="detail-head">
        <h2>{title}</h2>
        {subtitle && <p className="muted">{subtitle}</p>}
      </header>
      {children}
    </section>
  );
}

export function NotFound({ what, id, loaded, error }: { what: string; id: string; loaded: boolean; error: string | null }) {
  return (
    <DetailLayout title={`Unknown ${what}`}>
      {error && <p className="banner">Cannot reach the API: {error}</p>}
      <p className="muted">{loaded ? `No ${what} with id ${id}.` : "Loading…"}</p>
    </DetailLayout>
  );
}
