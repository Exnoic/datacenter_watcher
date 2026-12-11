import { render, screen } from "@testing-library/react";
import type { Job } from "../config/types";
import { JobList } from "./JobList";

const base: Job = { id: "1", server_serial: "A", status: "queued", steps: [], error: null, created_at: "2026-12-11T09:00:00Z", started_at: null, finished_at: null };

it("shows empty state", () => {
  render(<JobList jobs={[]} nameFor={(s) => s} />);
  expect(screen.getByText("No configuration jobs yet.")).toBeInTheDocument();
});

it("shows counts, names, steps and errors, newest first", () => {
  render(<JobList nameFor={(s) => `srv-${s}`} jobs={[
    base,
    { ...base, id: "2", server_serial: "B", status: "failed", created_at: "2026-12-11T09:05:00Z", error: "auth failed", steps: [{ name: "connect", status: "failed", error: "401" }] },
    { ...base, id: "3", server_serial: "C", status: "running", created_at: "2026-12-11T09:02:00Z" },
  ]} />);
  expect(screen.getByText(/1 running, 1 queued/)).toBeInTheDocument();
  expect(screen.queryByText(/at once/)).not.toBeInTheDocument();
  expect(screen.getByText("auth failed")).toBeInTheDocument();
  expect(screen.getByText("connect: failed (401)")).toBeInTheDocument();
  const names = screen.getAllByRole("strong").map((e) => e.textContent);
  expect(names).toEqual(["srv-B", "srv-C", "srv-A"]);
});

it("renders steps with duplicate names", () => {
  const dup = { name: "verify", status: "pending" as const, error: null };
  render(<JobList nameFor={(s) => s} jobs={[{ ...base, steps: [dup, dup] }]} />);
  expect(screen.getAllByText("verify: pending")).toHaveLength(2);
});

it("caps the list to the latest 50", () => {
  const jobs = Array.from({ length: 60 }, (_, i) => ({ ...base, id: String(i), created_at: `2026-12-11T09:${String(i).padStart(2, "0")}:00Z` }));
  render(<JobList nameFor={(s) => s} jobs={jobs} />);
  expect(screen.getAllByRole("strong")).toHaveLength(50);
  expect(screen.getByText(/showing the latest 50 of 60/)).toBeInTheDocument();
});
