// SPDX-License-Identifier: MIT
/** Pure helpers for a person's named calendars and the periods using them. */

import type { Calendar, DailyProgram, Period } from "./types.js";

/** Stands for the calendar being created, until it has an id. */
export const NEW_CALENDAR = "new";

/**
 * A presence period starting at `start` in `state`; only a "calendar"
 * period names a calendar.
 */
export function presencePeriod(
  start: string,
  state: string,
  calendarId?: string,
): Period {
  return state === "calendar" && calendarId
    ? { start, state, calendar_id: calendarId }
    : { start, state };
}

/** `periods` with the placeholder id replaced by `calendarId`. */
export function assignCalendar(
  periods: Period[],
  calendarId: string,
): Period[] {
  return periods.map((p) =>
    "state" in p && p.calendar_id === NEW_CALENDAR
      ? { ...p, calendar_id: calendarId }
      : p,
  );
}

/**
 * Calendars `program` names that are gone from `current` but were seen
 * before: a pasted day can bring back a calendar already removed.
 */
export function calendarsToRestore(
  program: DailyProgram,
  current: Record<string, Calendar>,
  seen: Record<string, Calendar>,
): Record<string, Calendar> {
  const restored: Record<string, Calendar> = {};
  for (const period of Object.values(program).flat()) {
    const id = "state" in period ? period.calendar_id : undefined;
    if (id && !current[id] && seen[id]) restored[id] = seen[id];
  }
  return restored;
}

/** A new calendar id (crypto.randomUUID needs a secure context). */
export function newCalendarId(): string {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
}

/** The gap handling choices, as labelled in the panel. */
export const GAP_OPTIONS = [
  { value: "exact", label: "Return home between events" },
  { value: "day_span", label: "Absent all day (first to last event)" },
  { value: "threshold", label: "Return home in long gaps only" },
];

/** How a calendar is read, in one line. */
export function calendarSummary(calendar: Calendar): string {
  const gap = calendar.gap_handling ?? "exact";
  const means = calendar.event_means === "present" ? "present" : "absent";
  const label = GAP_OPTIONS.find((o) => o.value === gap)?.label ?? gap;
  const minutes =
    gap === "threshold"
      ? ` (over ${calendar.gap_threshold_minutes ?? 0} min)`
      : "";
  return `${means} during events · ${label}${minutes}`;
}
