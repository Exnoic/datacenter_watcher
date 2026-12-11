import { render, screen } from "@testing-library/react";
import type { Job } from "../config/types";
import { JobList } from "./JobList";

const base: Job = { id: 1, server_serial: "A", status: "queued", steps: [], error: null, created_at: "t", started_at: null, finished_at: null };

it("shows empty state", () => {
  render(<JobList jobs={[]} nameFor={(s) => s} />);
  expect(screen.getByText("No configuration jobs yet.")).toBeInTheDocument();
});

it("shows counts, names, steps and errors", () => {
  render(<JobList nameFor={(s) => `srv-${s}`} jobs={[
    base,
    { ...base, id: 2, server_serial: "B", status: "failed", error: "auth failed", steps: [{ name: "ad", status: "failed", error: "401" }] },
    { ...base, id: 3, server_serial: "C", status: "running" },
  ]} />);
  expect(screen.getByText(/1 running, 1 queued/)).toBeInTheDocument();
  expect(screen.getByText("srv-B")).toBeInTheDocument();
  expect(screen.getByText("auth failed")).toBeInTheDocument();
  expect(screen.getByText("ad: failed (401)")).toBeInTheDocument();
});
