import { useEffect, useState } from "react";
import { toMessage } from "../api";
import { searchServers } from "./configApi";
import type { ServerHit } from "./types";

export const SEARCH_DEBOUNCE_MS = 300;

interface Outcome { query: string; hits: ServerHit[]; hasMore: boolean; error?: string }

/**
 * Debounced server-side search. Nothing is fetched for an empty query.
 * Results are stored with the query that produced them, so a stale answer never shows for a newer query.
 */
export function useServerSearch(query: string) {
  const [outcome, setOutcome] = useState<Outcome>();

  useEffect(() => {
    if (query === "") return;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      searchServers(query, 0, ctrl.signal).then(
        (res) => { setOutcome({ query, hits: res.items, hasMore: res.has_more }); },
        (e: unknown) => {
          if (!ctrl.signal.aborted) setOutcome({ query, hits: [], hasMore: false, error: toMessage(e) });
        },
      );
    }, SEARCH_DEBOUNCE_MS);
    return () => { clearTimeout(timer); ctrl.abort(); };
  }, [query]);

  const current = query !== "" && outcome?.query === query ? outcome : undefined;
  return {
    hits: current?.hits ?? [],
    hasMore: current?.hasMore ?? false,
    error: current?.error,
    searching: query !== "" && current === undefined,
  };
}
