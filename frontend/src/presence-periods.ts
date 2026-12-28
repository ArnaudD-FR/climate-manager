// SPDX-License-Identifier: MIT
/**
 * Pure helpers for the dated presence / absence periods.
 *
 * Period bounds are local "YYYY-MM-DDTHH:MM" strings (HA time zone, the
 * browser's in practice); in that fixed format string order is time
 * order, so the helpers compare strings and never build Date objects
 * from the bounds.
 */

import type {
  AbsenceSetback,
  ClimateConfig,
  Hass,
  PresencePeriod,
  PresencePeriodKind,
  RoomStatus,
} from "./types.js";

/** An absence of everyone longer than this proposes Frost protection. */
export const FROST_SUGGEST_DAYS = 2;

/** Panel labels of the absence setbacks. */
export const SETBACK_LABELS: Record<AbsenceSetback, string> = {
  reduced: "Reduced",
  frost_protection: "Frost protection",
};

const MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

/** True if at least one zone is in Time program & presences. */
export function hasPresenceZone(config: ClimateConfig | undefined): boolean {
  if (!config) return false;
  const zones = [config.default_zone, ...Object.values(config.zones ?? {})];
  return zones.some((zone) => zone?.mode === "time_program_presences");
}

/** A Date as a local "YYYY-MM-DDTHH:MM" string (the editor's value). */
export function toLocalInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-` +
    `${pad(date.getDate())}T${pad(date.getHours())}:` +
    `${pad(date.getMinutes())}`
  );
}

/** True if the period applies to the person (no person_ids = everyone). */
export function covers(period: PresencePeriod, personId: string): boolean {
  return !period.person_ids || period.person_ids.includes(personId);
}

/**
 * The saved periods a draft collides with: overlapping dates (ends excluded)
 * and a person in common (personIds undefined = everyone). The period being
 * edited is not its own conflict.
 */
export function overlappingPeriods(
  periods: PresencePeriod[] | undefined,
  draft: {
    periodId?: string;
    start: string;
    end: string;
    personIds?: string[];
  },
): PresencePeriod[] {
  const { periodId, start, end, personIds } = draft;
  if (!isLocalDateTime(start) || !isLocalDateTime(end) || end <= start) {
    return [];
  }
  return (periods ?? [])
    .filter(
      (p) =>
        p.id !== periodId &&
        start < p.end &&
        p.start < end &&
        (!personIds || personIds.some((id) => covers(p, id))),
    )
    .sort((a, b) => a.start.localeCompare(b.start));
}

/** Periods not ended at `now`, by start. */
export function currentAndUpcoming(
  periods: PresencePeriod[] | undefined,
  now: string,
): PresencePeriod[] {
  return (periods ?? [])
    .filter((p) => p.end > now)
    .sort((a, b) => a.start.localeCompare(b.start));
}

/**
 * True when times are shown on a 12-hour clock, per the HA profile's time
 * format; "language" and "system" follow that locale's convention (same
 * test as HA's own useAmPm).
 */
export function useAmPm(locale: Hass["locale"] | undefined): boolean {
  const format = locale?.time_format ?? "language";
  if (format === "12") return true;
  if (format === "24") return false;
  const language = format === "language" ? locale?.language : undefined;
  const test = new Date(2023, 0, 1, 22, 0, 0).toLocaleString(language);
  return test.includes("10");
}

/** "HH:MM" on the chosen clock: "21:05" or "9:05 PM". */
export function formatTime(time: string, amPm: boolean): string {
  if (!amPm) return time;
  const [hour, minute] = time.split(":").map(Number);
  const suffix = hour < 12 ? "AM" : "PM";
  return `${hour % 12 || 12}:${String(minute).padStart(2, "0")} ${suffix}`;
}

/** "2026-11-12T18:30" → "12 Nov 18:30" (or "12 Nov 6:30 PM"). */
export function formatPeriodDate(value: string, amPm = false): string {
  const [date, time] = value.split("T");
  const [, month, day] = date.split("-");
  const when = formatTime(time, amPm);
  return `${Number(day)} ${MONTHS[Number(month) - 1]} ${when}`;
}

/** An absence ends with a return home; a presence simply ends. */
export function periodEndLabel(kind: PresencePeriodKind): "Return" | "End" {
  return kind === "absent" ? "Return" : "End";
}

/** "YYYY-MM-DDTHH:MM" → its date and "HH:MM" ("" parts when empty). */
export function splitLocal(value: string): { date: string; time: string } {
  const [date = "", time = ""] = value.split("T");
  return { date, time };
}

/**
 * Join a date and a time ("HH:MM" or "HH:MM:SS", as ha-time-input sends)
 * into "YYYY-MM-DDTHH:MM". A part may still be empty while editing
 * ("2026-11-07T"); isLocalDateTime tells when both are set.
 */
export function joinLocal(date: string, time: string): string {
  if (!date && !time) return "";
  return `${date}T${time.slice(0, 5)}`;
}

/** True for a complete local "YYYY-MM-DDTHH:MM". */
export function isLocalDateTime(value: string): boolean {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value);
}

/**
 * Badge text for a person: the period covering them now ("Away until …",
 * "Home until …"), else the next one ("Away from …"), else null.
 */
export function personPeriodBadge(
  periods: PresencePeriod[] | undefined,
  personId: string,
  now: string,
  amPm = false,
): string | null {
  const own = currentAndUpcoming(periods, now).filter((p) =>
    covers(p, personId),
  );
  const period = own[0];
  if (!period) return null;
  const label = period.kind === "absent" ? "Away" : "Home";
  if (period.start <= now) {
    return `${label} until ${formatPeriodDate(period.end, amPm)}`;
  }
  return `${label} from ${formatPeriodDate(period.start, amPm)}`;
}

/**
 * person_ids to send: undefined (everyone) when every person is selected,
 * so persons added later are covered too.
 */
export function selectionToPersonIds(
  selected: string[],
  allPersonIds: string[],
): string[] | undefined {
  const everyone = allPersonIds.every((id) => selected.includes(id));
  return everyone ? undefined : [...selected].sort();
}

/**
 * Setback proposed for an absence of everyone from start to end (local
 * "YYYY-MM-DDTHH:MM"): Frost protection beyond FROST_SUGGEST_DAYS, as for
 * a holiday, else Reduced.
 */
export function suggestedSetback(start: string, end: string): AbsenceSetback {
  if (!isLocalDateTime(start) || !isLocalDateTime(end)) return "reduced";
  // Both read as UTC: a DST change does not shift the length.
  const ms = Date.parse(`${end}:00Z`) - Date.parse(`${start}:00Z`);
  return ms > FROST_SUGGEST_DAYS * 86_400_000 ? "frost_protection" : "reduced";
}

/**
 * Status of a period at `now`: null before its start, else "In progress"
 * and the rooms pre-heating for its return (names from roomName).
 */
export function periodStatus(
  period: PresencePeriod,
  now: string,
  rooms: RoomStatus[] | undefined,
  roomName: (areaId: string) => string,
): { preheating: string[] } | null {
  if (period.start > now) return null;
  const preheating = (rooms ?? [])
    .filter((room) => room.preheat_return === period.id)
    .map((room) => roomName(room.area_id));
  return { preheating };
}
