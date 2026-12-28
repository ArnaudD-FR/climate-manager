// SPDX-License-Identifier: MIT
/**
 * Climate Manager Panel — shared TypeScript types.
 *
 * Types for the WebSocket message contracts, config shapes,
 * and the HA `hass` connection object.
 */

/**
 * A person's named calendar: which HA calendar entity to watch, what an
 * active event means for presence, and how gaps between events are treated.
 */
export interface Calendar {
  name: string;
  entity_id: string;
  event_means: "absent" | "present";
  /** How gaps between consecutive events are treated. Default: "exact". */
  gap_handling?: "exact" | "day_span" | "threshold";
  /**
   * Only relevant when gap_handling="threshold". Gaps shorter than this
   * many minutes keep the person absent; longer gaps let them return home.
   */
  gap_threshold_minutes?: number;
}

/**
 * A single period entry in a daily program.
 * Discriminated union: exactly one of `mode` (schedule bar) or `state`
 * (presence bar) must be present. TypeScript will flag access to
 * `period.mode` without checking the
 * discriminant, preventing silent undefined rendering (WR-03).
 *
 * Presence periods with state "calendar" name one of the person's calendars.
 */
export type Period =
  | { start: string; mode: string; state?: never; calendar_id?: never }
  | {
      start: string;
      state: string;
      mode?: never;
      /** Only when state === "calendar"; absent = not chosen. */
      calendar_id?: string;
    };

/** Seven-day program map keyed by lowercase day abbreviation. */
export type DailyProgram = Record<
  "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun",
  Period[]
>;

/** Per-room configuration stored in ClimateConfig.rooms. */
export interface RoomConfig {
  /**
   * Absent = Default Zone member (D-06); UUID string for custom zone
   * (D-07). Sparse model — never written as null.
   */
  zone_id?: string;
  /**
   * Phase 12 (D-01): maximum lead time the coordinator may use.
   * Sparse — absent means default 240 minutes.
   */
  preheat_max_lead_minutes?: number;
}

/** Per-person configuration stored in ClimateConfig.persons. */
export interface PersonConfig {
  mode?: string;
  room_ids?: string[];
  schedule?: DailyProgram;
  // Phase 7: even/odd week scheduling (SCHED-01, SCHED-03)
  schedule_type?: "single" | "even_odd";
  schedule_even?: DailyProgram;
  schedule_odd?: DailyProgram;
  /** Named calendars, by id; the backend removes the unused ones. */
  calendars?: Record<string, Calendar>;
  /** The Calendar mode's calendar. */
  calendar_id?: string;
  // Phase 11/12 (D-02): wake-up advance in minutes; absent = 60.
  // Backend key was renamed; coordinator reads old key with fallback.
  wakeup_advance_minutes?: number;
}

/** Custom zone configuration stored in ClimateConfig.zones. */
export interface ZoneConfig {
  /** Display name for the zone (user-editable). */
  name: string;
  /** Same enum as global_mode values. */
  mode: string;
  /** Same structure as global_time_program (7-day weekly schedule). */
  time_program: DailyProgram;
  /**
   * Phase 12 (GAP-01): per-zone pre-heat enable flag.
   * Sparse — absent means disabled (default false).
   */
  preheat_enabled?: boolean;
}

/** Full integration configuration returned by climate_manager/get_config. */
/** Presence or absence over a dated period. */
export type PresencePeriodKind = "absent" | "present";

/** What an absence of everyone holds while away. */
export type AbsenceSetback = "reduced" | "frost_protection";

/**
 * A dated presence / absence period: overrides the presence mode of the
 * persons it covers from start (included) to end (excluded).
 * Bounds are local "YYYY-MM-DDTHH:MM" times in the HA time zone.
 */
export interface PresencePeriod {
  id: string;
  kind: PresencePeriodKind;
  start: string;
  end: string;
  /** Absent = everyone, time program zones included. */
  person_ids?: string[];
  /** Absence of everyone only; absent = Reduced. */
  setback?: AbsenceSetback;
}

export interface ClimateConfig {
  /** Phase 14 (D-01): Default Zone stored as first-class ZoneConfig. */
  default_zone: ZoneConfig;
  period_temperatures: Record<string, number>;
  /** ZONE-01: custom zones keyed by UUID. Empty = all rooms in Default Zone. */
  zones: Record<string, ZoneConfig>;
  rooms: Record<string, RoomConfig>;
  persons: Record<string, PersonConfig>;
  climate_entities: string[];
  /** CALIB-01: global alignment on/off. Absent = false (sparse config). */
  alignment_enabled?: boolean;
  /**
   * CALIB-04: jitter threshold in degrees C. Absent = 0.5 (sparse config).
   * TODO(phase-10): no mutation path exists yet — backend const only.
   * Remove this field or add a setAlignmentThreshold WS command in
   * the phase that exposes threshold configuration to the user.
   */
  alignment_threshold?: number;
  /**
   * Phase 13 (D-01): Matter entity pairings.
   * Key: a pairable (vendor cloud) climate entity_id.
   * Value: list of Matter climate entity_ids paired to that entity.
   * Sparse — absent key means no mapping for that room.
   */
  matter_mappings?: Record<string, string[]>;
  /** Pre-heat cap before the return from an absence; absent = 12 h. */
  preheat_return_max_lead_minutes?: number;
  /** Controlled boiler; absent = no boiler control (sparse config). */
  boiler?: BoilerConfig;
  /** Dated presence / absence periods; ended ones are pruned. */
  presence_periods?: PresencePeriod[];
  /**
   * get_config only: entities that can drive a boiler (heating climate
   * devices, user-facing switches / input_booleans that are not valve or
   * room thermostat accessories).
   */
  boiler_candidates?: string[];
  /**
   * Phase 13 (A2 Option A/C): backend-derived list of all Matter climate
   * entity_ids known to HA. Read-only — never written to storage.
   */
  matter_entities?: string[];
  /**
   * Phase 13 (A2 Option A/C): backend-derived list of the climate
   * entity_ids a vendor can pair with Matter entities. Read-only — never
   * written to storage.
   */
  pairable_entities?: string[];
}

/** Per-room live status entry inside StatusPayload.rooms_status. */
export interface RoomStatus {
  area_id: string;
  name: string;
  entity_ids?: string[];
  temperature?: number | null;
  humidity?: number | null;
  active_period?: string | null;
  /** Room period sensor entity_id (resolved from the HA entity registry). */
  period_entity_id?: string | null;
  /** Learned pre-heat heating rate sensor entity_id. */
  preheat_rate_entity_id?: string | null;
  /** Learned pre-heat anticipation sensor entity_id. */
  preheat_anticipation_entity_id?: string | null;
  /** Room temperature sensor (HA area setting or auto-discovered). */
  temperature_entity_id?: string | null;
  /** Room humidity sensor (HA area setting or auto-discovered). */
  humidity_entity_id?: string | null;
  present_person_count: number;
  /** True when at least one entity reports current_temperature (TRV). */
  has_trv?: boolean;
  /** Phase 12 (D-10): pre-heat is active this cycle. */
  preheat_active?: boolean;
  /**
   * Phase 12 (D-10): target temperature being pre-heated to.
   * Null when preheat_active is false.
   */
  preheat_target?: number | null;
  /**
   * Phase 12 (D-10): true when pre-heat is enabled but cannot run
   * (no person schedule — presence-only suppression).
   */
  preheat_suppressed?: boolean;
  /**
   * Learned heating rate in minutes per °C (median of the last samples).
   * Null while learning (fewer than 3 samples).
   */
  preheat_rate?: number | null;
  /** Number of stored pre-heat samples for the room. */
  preheat_samples?: number;
  /**
   * Lead (minutes) computed for the next occupied time; null when no
   * pre-heat is expected.
   */
  preheat_lead?: number | null;
  /** °C currently added to the TRV setpoint by the pre-heat boost. */
  preheat_boost?: number | null;
  /** Id of the household absence whose return the pre-heat is for. */
  preheat_return?: string | null;
  /**
   * Learned pre-heat anticipation (minutes): the boost (valve wide open)
   * is released once the target is this close at the current heating
   * speed; tuned on the overshoot that follows.
   */
  preheat_anticipation?: number | null;
}

/** Per-zone live status entry inside StatusPayload.zones. */
export interface ZoneStatus {
  mode: string;
  active_period: string | null;
  /** Zone mode select entity_id (null when not registered). */
  mode_entity_id?: string | null;
  /** Zone period sensor entity_id (null when not registered). */
  period_entity_id?: string | null;
}

/** Payload pushed by subscribe_status and returned by get_status. */
export interface StatusPayload {
  /** Phase 14 (D-13): per-zone mode and active period keyed by zone id. */
  zones: Record<string, ZoneStatus>;
  present_persons: string[];
  rooms_status: RoomStatus[];
  /** Boiler state; null when no boiler is controlled. */
  boiler?: BoilerStatus | null;
}

/**
 * Boiler control: heats while at least one room's period is Normal,
 * Comfort or Pre-heat. hvac modes apply to a climate entity only.
 */
export interface BoilerConfig {
  entity_id: string;
  on_hvac_mode?: string;
  off_hvac_mode?: string;
  min_on_minutes?: number;
  min_off_minutes?: number;
  /** Sensors recorded with pre-heat samples (else the vendor's reading). */
  outdoor_temperature_entity_id?: string;
  flow_temperature_entity_id?: string;
}

/** Live boiler state in the status payload. */
export interface BoilerStatus {
  entity_id: string;
  /** Last known state; null until read from the entity. */
  on: boolean | null;
  /** Rooms needing heat (area ids). */
  demand_rooms: string[];
  /** Why each room needs heat: "period", "valve", "below_setpoint". */
  demand_reasons?: Record<string, string[]>;
  /** ISO time a pending switch waits for (min on/off), else null. */
  waiting_until: string | null;
  /** Boiler demand binary sensor (resolved from the registry). */
  demand_entity_id?: string | null;
  /** Brand reporting the boiler's readings ("ViCare"), else null. */
  vendor?: string | null;
}

/** Per-TRV alignment status returned by get_alignment_status. */
export interface TRVAlignmentEntry {
  entity_id: string | null;
  /** Physical device carrying the offset; null for entity-based rows. */
  device_id?: string | null;
  area_id: string;
  friendly_name: string;
  supports_alignment: boolean;
  /** Label of the vendor aligning this row ("Tado X"), else null. */
  vendor?: string | null;
  trv_temperature: number | null;
  room_temperature: number | null;
  /**
   * Current offset: the last one written by Climate Manager, else the one
   * the vendor reports. Null when not alignable or unknown.
   */
  current_offset: number | null;
  last_aligned_at: string | null;
}

/** A vendor whose readings are polled from a cloud. */
export interface CloudPolling {
  vendor: string;
  /** Refresh interval in seconds. */
  interval: number;
}

/**
 * Minimal subset of the HA `HomeAssistant` object exposed to a custom panel.
 * HA injects this as the `hass` property on the root panel element.
 */
export interface Hass {
  /** User profile locale (Settings → Profile). */
  locale?: {
    language: string;
    /** "language" / "system": follow the language / the browser. */
    time_format?: "language" | "system" | "12" | "24";
    date_format?: string;
    first_weekday?: string;
  };
  connection: {
    sendMessagePromise<T = unknown>(msg: Record<string, unknown>): Promise<T>;
    subscribeMessage<T = unknown>(
      callback: (msg: T) => void,
      subscribeMessage: Record<string, unknown>,
      options?: { resubscribe?: boolean },
    ): Promise<() => void>;
    /** True while the WebSocket is open. */
    readonly connected: boolean;
    /** "ready": (re)connected; "disconnected": socket lost. */
    addEventListener(
      event: "ready" | "disconnected",
      listener: () => void,
    ): void;
    removeEventListener(
      event: "ready" | "disconnected",
      listener: () => void,
    ): void;
  };
  states: Record<
    string,
    { state: string; attributes: Record<string, unknown> }
  >;
  areas: Record<
    string,
    { area_id: string; name: string; floor_id: string | null }
  >;
  floors: Record<
    string,
    { floor_id: string; name: string; level: number; icon?: string | null }
  >;
  /** Entity registry display entries (device link used for dedup). */
  entities?: Record<
    string,
    {
      entity_id: string;
      device_id?: string | null;
      platform?: string;
      entity_category?: string | null;
      hidden?: boolean;
    }
  >;
  callService(
    domain: string,
    service: string,
    serviceData?: Record<string, unknown>,
  ): Promise<void>;
}

// ---------------------------------------------------------------------------
// Period color palettes (D-03 — fixed semantic colors, NOT theme variables)
// ---------------------------------------------------------------------------

/** Colors for 4-mode schedule bars. */
export const PERIOD_COLORS: Record<string, string> = {
  frost_protection: "#1565C0",
  reduced: "#0277BD",
  normal: "#F57C00",
  comfort: "#C62828",
  preheat: "#E65100", // room period only (pre-heat badge color)
};

/** Colors for 2-mode presence bars. */
export const PRESENCE_COLORS: Record<string, string> = {
  present: "#2E7D32",
  absent: "#9E9E9E",
  calendar: "#5C6BC0", // Phase 11 — UI-SPEC calendar color (indigo-400)
};

/** Short single-character labels for accessibility (F/R/N/C, P/A). */
export const PERIOD_LABELS: Record<string, string> = {
  frost_protection: "F",
  reduced: "R",
  normal: "N",
  comfort: "C",
  present: "P",
  absent: "A",
  calendar: "C", // Phase 11
};

/** Full display names shown inside period blocks (ellipsized when narrow). */
export const PERIOD_DISPLAY_NAMES: Record<string, string> = {
  frost_protection: "Frost protection",
  reduced: "Reduced",
  normal: "Normal",
  comfort: "Comfort",
  present: "Present",
  absent: "Absent",
  calendar: "Calendar", // Phase 11
  preheat: "Pre-heat", // room period while pre-heat holds its setpoint
};

// ---------------------------------------------------------------------------
// Zone color palette — Default Zone + 8 distinct custom zone colors
// ---------------------------------------------------------------------------

export interface ZoneColor {
  background: string;
  color: string;
  border: string;
}

/**
 * A zone color from its hue. The text color is the hue mixed with the
 * theme's text color: darker on a light theme, lighter on a dark one, so a
 * zone name reads at >= 4.5:1 on its card and its chip in HA's light and
 * dark themes (and follows a custom theme). The chip tint and border are
 * the hue over the card.
 */
function zoneColor(hue: string): ZoneColor {
  return {
    background: `color-mix(in srgb, ${hue} 12%, transparent)`,
    color: `color-mix(in srgb, ${hue} 60%, var(--primary-text-color, #212121))`,
    border: `color-mix(in srgb, ${hue} 30%, transparent)`,
  };
}

/** Index 0 = Default Zone (violet). Indices 1+ = custom zone palette. */
export const ZONE_COLORS: ZoneColor[] = [
  "#7c3aed", // violet
  "#0d9488", // teal
  "#d97706", // amber
  "#0284c7", // sky
  "#be123c", // rose
  "#16a34a", // green
  "#4f46e5", // indigo
  "#db2777", // pink
  "#475569", // slate
].map(zoneColor);

/** Stable 32-bit string hash (preferred palette slot of a zone). */
function zoneHash(zoneId: string): number {
  let hash = 0;
  for (let i = 0; i < zoneId.length; i++) {
    hash = (hash * 31 + zoneId.charCodeAt(i)) >>> 0;
  }
  return hash;
}

/**
 * Returns the color of a zone.
 * Default Zone (no zone_id) → violet (index 0), never used by custom zones.
 * Custom zones: walked in zoneIds order (config.zones = creation order),
 * each takes its hash-preferred slot or the next free one, so zones never
 * share a color until the palette is exhausted. A zone keeps its color when
 * others are added after it.
 */
export function getZoneColor(
  zoneId: string | undefined,
  zoneIds: string[],
): ZoneColor {
  if (!zoneId) return ZONE_COLORS[0];
  const slots = ZONE_COLORS.length - 1;
  const used = new Set<number>();
  for (const id of zoneIds) {
    let slot = zoneHash(id) % slots;
    if (used.size < slots) {
      while (used.has(slot)) slot = (slot + 1) % slots;
    }
    if (id === zoneId) return ZONE_COLORS[1 + slot];
    used.add(slot);
  }
  // Unknown zone (stale config): hash-preferred slot.
  return ZONE_COLORS[1 + (zoneHash(zoneId) % slots)];
}
