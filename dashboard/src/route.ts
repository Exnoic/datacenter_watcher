import { useMemo, useSyncExternalStore } from "react";

/** Client-side routes. They live in the URL hash so deep links work without server-side routing. */
export type Route =
  | { page: "dashboard" }
  | { page: "config" }
  | { page: "server"; id: string }
  | { page: "sensor"; id: string };

export function parseRoute(hash: string): Route {
  const [, section, id] = /^#\/([^/]*)\/?(.*)$/.exec(hash) ?? [];
  const decoded = safeDecode(id ?? "");
  if (section === "config") return { page: "config" };
  if (section === "servers" && decoded) return { page: "server", id: decoded };
  if (section === "sensors" && decoded) return { page: "sensor", id: decoded };
  return { page: "dashboard" };
}

function safeDecode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return "";
  }
}

export function routeHref(route: Route): string {
  switch (route.page) {
    case "dashboard": return "#/";
    case "config": return "#/config";
    case "server": return `#/servers/${encodeURIComponent(route.id)}`;
    case "sensor": return `#/sensors/${encodeURIComponent(route.id)}`;
  }
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => {
    window.removeEventListener("hashchange", onChange);
  };
}

export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  return useMemo(() => parseRoute(hash), [hash]);
}
