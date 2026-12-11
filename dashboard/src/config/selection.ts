import type { Selection, ServerHit } from "./types";

/** A copy of the selection with the server added, or removed if it was already in. */
export function toggled(selected: Selection, server: ServerHit): Selection {
  const next = new Map(selected);
  if (!next.delete(server.serial_number)) next.set(server.serial_number, server);
  return next;
}
