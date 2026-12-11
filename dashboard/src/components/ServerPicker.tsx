import { useState } from "react";
import { useServerSearch } from "../config/useServerSearch";
import type { Selection, ServerHit } from "../config/types";

/**
 * Search-and-multi-select of servers. Nothing is listed until the user types: the table can hold thousands of rows.
 * The selection is kept whole by the parent, so picked servers stay visible whatever the current search shows.
 */
export function ServerPicker({ selected, onToggle, legend, searchLabel = "Search servers by name, IP or serial" }: {
  selected: Selection;
  onToggle: (server: ServerHit) => void;
  legend: string;
  searchLabel?: string;
}) {
  const [filter, setFilter] = useState("");
  const query = filter.trim();
  const { hits, hasMore, searching, error } = useServerSearch(query);
  const unselectedHits = hits.filter((s) => !selected.has(s.serial_number));

  return (
    <fieldset>
      <legend>{legend} ({selected.size} selected)</legend>
      <label>{searchLabel}
        <input value={filter} onChange={(e) => { setFilter(e.target.value); }} />
      </label>
      {selected.size > 0 && (
        <ul className="server-pick" aria-label="Selected servers">
          {[...selected.values()].map((s) => (
            <li key={s.serial_number}>
              <label>
                <input type="checkbox" checked onChange={() => { onToggle(s); }} /> {s.name} <span className="muted">{s.ip}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
      {query === "" && <p className="muted">Type to search servers.</p>}
      {searching && <p className="muted" role="status">Searching…</p>}
      {error && <p className="banner">Search failed: {error}</p>}
      {query !== "" && !searching && !error && unselectedHits.length === 0 && (
        <p className="muted">{hits.length === 0 ? "No servers match." : "No other servers match."}</p>
      )}
      <ul className="server-pick" aria-label="Search results">
        {unselectedHits.map((s) => (
          <li key={s.serial_number}>
            <label>
              <input type="checkbox" checked={false} onChange={() => { onToggle(s); }} /> {s.name} <span className="muted">{s.ip}</span>
            </label>
          </li>
        ))}
      </ul>
      {hasMore && <p className="muted">More servers match. Narrow the search to see them.</p>}
    </fieldset>
  );
}
