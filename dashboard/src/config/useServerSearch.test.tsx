import { act, renderHook } from "@testing-library/react";
import { jsonResponse } from "../test/fixtures";
import { SEARCH_DEBOUNCE_MS, useServerSearch } from "./useServerSearch";

const hit = (name: string) => ({ serial_number: name, name, ip: "10.0.0.1" });
const flush = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

describe("useServerSearch", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("makes no request and reports nothing for an empty query", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useServerSearch(""));
    await flush(SEARCH_DEBOUNCE_MS * 3);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ hits: [], hasMore: false, searching: false });
  });

  it("never shows results of an older query for a newer one", async () => {
    let finishSecond: (r: Response) => void = () => undefined;
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ items: [hit("a-1")], has_more: false }))
      .mockReturnValueOnce(new Promise<Response>((resolve) => { finishSecond = resolve; }));
    vi.stubGlobal("fetch", fetchMock);
    const { result, rerender } = renderHook(({ q }) => useServerSearch(q), { initialProps: { q: "a" } });
    expect(result.current.searching).toBe(true);
    await flush(SEARCH_DEBOUNCE_MS);
    expect(result.current.hits.map((h) => h.name)).toEqual(["a-1"]);

    rerender({ q: "ab" });
    expect(result.current.hits).toEqual([]); // before the debounce fires
    expect(result.current.searching).toBe(true);
    await flush(SEARCH_DEBOUNCE_MS);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.hits).toEqual([]); // request in flight, "a" results must not leak
    expect(result.current.searching).toBe(true);

    finishSecond(jsonResponse({ items: [hit("ab-1")], has_more: true }));
    await flush(0);
    expect(result.current.hits.map((h) => h.name)).toEqual(["ab-1"]);
    expect(result.current).toMatchObject({ hasMore: true, searching: false });
  });
});
