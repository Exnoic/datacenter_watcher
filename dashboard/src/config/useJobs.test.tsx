import { act, renderHook } from "@testing-library/react";
import { jsonResponse } from "../test/fixtures";
import type { Job } from "./types";
import { POLL_MS, useJobs } from "./useJobs";

const job = (status: Job["status"]): Job => ({
  id: 1, server_serial: "A", status, steps: [], error: null, created_at: "t", started_at: null, finished_at: null,
});

describe("useJobs", () => {
  it("polls while a job is active and stops once all are done", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([job("running")]))
      .mockResolvedValueOnce(jsonResponse([job("succeeded")]))
      .mockResolvedValue(jsonResponse([job("succeeded")]));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useJobs());
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(result.current.jobs[0]?.status).toBe("running");
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS); });
    expect(result.current.jobs[0]?.status).toBe("succeeded");
    const calls = fetchMock.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS * 3); });
    expect(fetchMock.mock.calls.length).toBe(calls);
  });

  it("reports load errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ detail: "down" }, 500)));
    const { result } = renderHook(() => useJobs());
    await vi.waitFor(() => { expect(result.current.error).toBe("down"); });
  });
});
