import { act, renderHook } from "@testing-library/react";
import { jsonResponse } from "../test/fixtures";
import type { Job } from "./types";
import { POLL_MS, useJobs } from "./useJobs";

const job = (status: Job["status"]): Job => ({
  id: "1", server_serial: "A", server_name: "a", status, steps: [], error: null, created_at: "t", started_at: null, finished_at: null,
});
const flush = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

describe("useJobs", () => {
  beforeEach(() => { vi.useFakeTimers(); });

  it("polls while a job is active and stops once all are done", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([job("running")]))
      .mockResolvedValueOnce(jsonResponse([job("succeeded")]))
      .mockResolvedValue(jsonResponse([job("succeeded")]));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useJobs());
    await flush(0);
    expect(result.current.jobs[0]?.status).toBe("running");
    await flush(POLL_MS);
    expect(result.current.jobs[0]?.status).toBe("succeeded");
    const calls = fetchMock.mock.calls.length;
    await flush(POLL_MS * 3);
    expect(fetchMock.mock.calls.length).toBe(calls);
  });

  it("does not stack or cancel requests when the backend is slower than the poll interval", async () => {
    let n = 0;
    const fetchMock = vi.fn(() => new Promise<Response>((resolve) => {
      n += 1;
      const status = n < 3 ? "running" : "succeeded";
      setTimeout(() => { resolve(jsonResponse([job(status)])); }, POLL_MS * 1.5);
    }));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useJobs());
    await flush(POLL_MS * 1.5);
    expect(result.current.jobs[0]?.status).toBe("running");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await flush(POLL_MS + POLL_MS * 1.5);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await flush(POLL_MS + POLL_MS * 1.5);
    expect(result.current.jobs[0]?.status).toBe("succeeded");
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("refresh triggers an immediate reload", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse([])));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useJobs());
    await flush(0);
    act(() => { result.current.refresh(); });
    await flush(0);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("keeps retrying after an error while jobs were active", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([job("running")]))
      .mockResolvedValueOnce(jsonResponse({ detail: "blip" }, 500))
      .mockResolvedValue(jsonResponse([job("succeeded")]));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useJobs());
    await flush(POLL_MS);
    expect(result.current.error).toBe("blip");
    await flush(POLL_MS);
    expect(result.current.error).toBeUndefined();
    expect(result.current.jobs[0]?.status).toBe("succeeded");
  });

  it("reports an initial load error without retrying", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: "down" }, 500));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useJobs());
    await flush(0);
    expect(result.current.error).toBe("down");
    await flush(POLL_MS * 3);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("ignores a response that arrives after unmount and schedules nothing", async () => {
    let resolve: (r: Response) => void = () => undefined;
    const fetchMock = vi.fn(() => new Promise<Response>((r) => { resolve = r; }));
    vi.stubGlobal("fetch", fetchMock);
    const { unmount } = renderHook(() => useJobs());
    unmount();
    resolve(jsonResponse([job("running")]));
    await flush(POLL_MS * 3);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
