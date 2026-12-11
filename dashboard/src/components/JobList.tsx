import type { Job } from "../config/types";

const SHOWN = 50;

export function JobList({ jobs, nameFor }: { jobs: Job[]; nameFor: (serial: string) => string }) {
  if (!jobs.length) return <p className="muted">No configuration jobs yet.</p>;
  const running = jobs.filter((j) => j.status === "running").length;
  const queued = jobs.filter((j) => j.status === "queued").length;
  const recent = [...jobs].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, SHOWN);
  return (
    <div>
      <p className="muted">{running} running, {queued} queued{jobs.length > SHOWN ? `, showing the latest ${String(SHOWN)} of ${String(jobs.length)}` : ""}</p>
      <ul className="jobs">
        {recent.map((job) => (
          <li key={job.id} className={`job job-${job.status}`}>
            <div className="row">
              <strong>{nameFor(job.server_serial)}</strong>
              <span className="badge">{job.status}</span>
            </div>
            {job.error && <p className="banner">{job.error}</p>}
            <ol className="steps">
              {job.steps.map((s, i) => (
                <li key={i}>{s.name}: {s.status}{s.error ? ` (${s.error})` : ""}</li>
              ))}
            </ol>
          </li>
        ))}
      </ul>
    </div>
  );
}
