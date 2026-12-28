/**
 * Time range of the room history graphs: one choice for every room card,
 * applied at once to the cards already on the page, and remembered.
 */

export const HISTORY_HOURS: Array<[number, string]> = [
  [6, "6 h"],
  [24, "24 h"],
  [72, "3 days"],
  [168, "7 days"],
];
const STORAGE_KEY = "climate-manager-history-hours";
const DEFAULT_HOURS = 24;

type Listener = (hours: number) => void;

const listeners = new Set<Listener>();
/** Choice of this page, kept when storage is unavailable. */
let chosen: number | null = null;

export function historyHours(): number {
  if (chosen !== null) return chosen;
  try {
    const stored = Number(localStorage.getItem(STORAGE_KEY));
    if (HISTORY_HOURS.some(([h]) => h === stored)) return stored;
  } catch {
    // storage unavailable (private window, blocked site data)
  }
  return DEFAULT_HOURS;
}

export function setHistoryHours(hours: number): void {
  chosen = hours;
  try {
    localStorage.setItem(STORAGE_KEY, String(hours));
  } catch {
    // storage unavailable: the choice lasts as long as the page
  }
  for (const listener of listeners) listener(hours);
}

/** Call listener on each new choice; returns the unsubscribe function. */
export function onHistoryHours(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
