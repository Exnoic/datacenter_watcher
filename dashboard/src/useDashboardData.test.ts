import { act, renderHook, waitFor } from "@testing-library/react";
import { useDashboardData } from "./useDashboardData";
import { jsonResponse, makeNotification, makeSensor, makeServer } from "./test/fixtures";

const routes: Record<string, unknown> = {
  "/api/servers": [makeServer()],
  "/api/sensors": [makeSensor()],
  "/api/temperatures/latest": { servers: [], sensors: [] },
  "/api/notifications": [makeNotification()],
  "/api/settings": { default_temp_threshold: 32 },
};

function stubApi(fail = false) {
  const fn = vi.fn((url: string) =>
    Promise.resolve(fail ? new Response("", { status: 500 }) : jsonResponse(routes[url] ?? null)),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("useDashboardData", () => {
  it("loads all five resources", async () => {
    stubApi();
    const { result } = renderHook(() => useDashboardData());
    await waitFor(() => { expect(result.current.servers).toHaveLength(1); });
    expect(result.current.sensors).toHaveLength(1);
    expect(result.current.notifications[0]?.message).toBe("Fan failed");
    expect(result.current.error).toBeNull();
    expect(result.current.settings?.default_temp_threshold).toBe(32);
  });

  it("still loads the dashboard when only the settings request fails", async () => {
    delete routes["/api/settings"];
    const fn = vi.fn((url: string) => Promise.resolve(
      url === "/api/settings" ? new Response("", { status: 500 }) : jsonResponse(routes[url] ?? null)));
    vi.stubGlobal("fetch", fn);
    const { result } = renderHook(() => useDashboardData());
    await waitFor(() => { expect(result.current.servers).toHaveLength(1); });
    expect(result.current.settings).toBeNull();
    expect(result.current.error).toBeNull();
    routes["/api/settings"] = { default_temp_threshold: 32 };
  });

  it("reports an error and keeps empty data when the API fails", async () => {
    stubApi(true);
    const { result } = renderHook(() => useDashboardData());
    await waitFor(() => { expect(result.current.error).toMatch(/HTTP 500/); });
    expect(result.current.servers).toEqual([]);
  });

  it("polls every 5 seconds and stops polling on unmount", async () => {
    vi.useFakeTimers();
    const fetchMock = stubApi();
    const { unmount } = renderHook(() => useDashboardData());
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(fetchMock).toHaveBeenCalledTimes(5);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(fetchMock).toHaveBeenCalledTimes(10);
    unmount();
    await vi.advanceTimersByTimeAsync(20000);
    expect(fetchMock).toHaveBeenCalledTimes(10);
  });

  it("refresh() refetches immediately", async () => {
    const fetchMock = stubApi();
    const { result } = renderHook(() => useDashboardData());
    await waitFor(() => { expect(result.current.servers).toHaveLength(1); });
    act(() => { result.current.refresh(); });
    await waitFor(() => { expect(fetchMock).toHaveBeenCalledTimes(10); });
  });
});
