import type { Job } from "../config/types";

export function JobList({ jobs, nameFor }: { jobs: Job[]; nameFor: (serial: string) => string }) {
  if (!jobs.length) return <p className="muted">No configuration jobs yet.</p>;
  const running = jobs.filter((j) => j.status === "running").length;
  const queued = jobs.filter((j) => j.status === "queued").length;
  return (
    <div>
      <p className="muted">{running} running, {queued} queued (up to 10 run at once)</p>
      <ul className="jobs">
        {[...jobs].sort((a, b) => b.id - a.id).map((job) => (
          <li key={job.id} className={`job job-${job.status}`}>
            <div className="row">
              <strong>{nameFor(job.server_serial)}</strong>
              <span className="badge">{job.status}</span>
            </div>
            {job.error && <p className="banner">{job.error}</p>}
            <ol className="steps">
              {job.steps.map((s) => (
                <li key={s.name}>{s.name}: {s.status}{s.error ? ` (${s.error})` : ""}</li>
              ))}
            </ol>
          </li>
        ))}
      </ul>
    </div>
  );
}
