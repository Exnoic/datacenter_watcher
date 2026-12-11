import { jsonResponse } from "./fixtures";

/** Stub `fetch` with exact-URL (query string included) route handlers; unknown URLs answer 404. */
export function stubRoutes(routes: Record<string, () => Response>) {
  const fn = vi.fn((url: string) => Promise.resolve(routes[url]?.() ?? jsonResponse({ detail: "no route" }, 404)));
  vi.stubGlobal("fetch", fn);
  return fn;
}
