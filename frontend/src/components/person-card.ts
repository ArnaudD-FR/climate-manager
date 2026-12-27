// SPDX-License-Identifier: MIT
/**
 * Climate Manager Panel — Person Card component (UI-04).
 *
 * Expandable card per person. Collapsed: name + presence mode badge + dot.
 * Expanded: presence mode selector (4-option select), room association
 * chips, presence schedule bar (only visible when mode === "scheduled").
 *
 * Auto-save on all changes (D-08). Presence time-bar saves on interaction
 * end (D-09). Toast feedback on success/error (D-10).
 * D-15 (updated): always collapsed by default.
 * D-21: four presence modes — scheduled, ha, force_present, force_absent.
 * D-22: default schedule seeded on first switch to scheduled mode.
 */

import { LitElement, html, css, type PropertyValues } from "lit";
import { property, state } from "lit/decorators.js";
import { live } from "lit/directives/live.js";

import type {
  Calendar,
  PersonConfig,
  DailyProgram,
  Period,
  PresencePeriod,
  StatusPayload,
} from "../types.js";
import type { WsClient } from "../ws-client.js";
import type { ClimateManagerPanel } from "../main.js";
import { programToDays, dayIndexToKey } from "./global-settings-tab.js";
import {
  chipStyles,
  sectionLabelStyles,
  selectStyles,
  expandIconStyles,
  scheduleHintStyles,
  floorGroupLabelStyles,
} from "../shared-styles.js";

import {
  haAreaAdd,
  haButton,
  haItemChip,
  haNumber,
  haSelect,
} from "../ha-controls.js";
import { navigateTo } from "../ha-nav.js";
import { scrollCardIntoView } from "../panel-route.js";
import {
  NEW_CALENDAR,
  assignCalendar,
  calendarsToRestore,
  newCalendarId,
} from "../calendars.js";
import "./calendar-dialog.js";
import "./time-bar.js";

// Presence mode constants (D-21)
const PRESENCE_MODE_SCHEDULED = "scheduled";
const PRESENCE_MODE_HA = "ha";
const PRESENCE_MODE_FORCE_PRESENT = "force_present";
const PRESENCE_MODE_FORCE_ABSENT = "force_absent";
const PRESENCE_MODE_CALENDAR = "calendar";

// Default schedule seeded on first switch to Scheduled mode (D-22)
const DEFAULT_SCHEDULE: DailyProgram = {
  mon: [
    { start: "00:00", state: "present" },
    { start: "08:00", state: "absent" },
    { start: "18:00", state: "present" },
  ],
  tue: [
    { start: "00:00", state: "present" },
    { start: "08:00", state: "absent" },
    { start: "18:00", state: "present" },
  ],
  wed: [
    { start: "00:00", state: "present" },
    { start: "08:00", state: "absent" },
    { start: "18:00", state: "present" },
  ],
  thu: [
    { start: "00:00", state: "present" },
    { start: "08:00", state: "absent" },
    { start: "18:00", state: "present" },
  ],
  fri: [
    { start: "00:00", state: "present" },
    { start: "08:00", state: "absent" },
    { start: "18:00", state: "present" },
  ],
  sat: [{ start: "00:00", state: "present" }],
  sun: [{ start: "00:00", state: "present" }],
};

// ISO week-parity helpers — implemented in week-parity.ts to allow
// node --experimental-strip-types tests without Lit decorator transforms.
// Re-exported here so callers can import from person-card.ts directly.
import { getISOWeekNumber, getWeekParity } from "./week-parity.js";

// Presence-mode display helpers (Phase 10 / UI-01, UI-02).
// Pure functions — no Lit deps — imported for consistent labels and
// conditional option rendering (D-04) and stuck-mode hint (D-05).
import { haOptionLabel, presenceModeHint } from "./presence-mode.js";
import {
  personPeriodBadge,
  toLocalInput,
  useAmPm,
} from "../presence-periods.js";
export { getISOWeekNumber, getWeekParity };

export interface RoomChoice {
  id: string;
  name: string;
  /** Floor ID from hass.areas — used for grouping chips by floor. */
  floorId: string | null;
  /** Floor name, the label of the room's floor group. */
  secondary?: string;
}

export class PersonCard extends LitElement {
  @property({ type: String }) personId!: string;
  @property({ type: String }) personName!: string;
  @property({ attribute: false }) config!: PersonConfig;
  @property({ attribute: false }) roomChoices: RoomChoice[] = [];
  @property({ attribute: false }) ws!: WsClient;
  @property({ attribute: false }) panel!: ClimateManagerPanel;
  @property({ attribute: false }) status: StatusPayload | null = null;
  /** Dated presence / absence periods (all persons'). */
  @property({ attribute: false }) presencePeriods: PresencePeriod[] = [];

  @state() _expanded = false;
  // Active week for even/odd schedule mode (D-10: not persisted).
  // Recalculated from ISO week parity each time the card expands (D-09).
  @state() private _activeWeek: "even" | "odd" = "even";
  /** True while the URL names this card. */
  @property({ type: Boolean }) autoExpand = false;
  /** Route change counter (main.ts): reset to the URL card when it moves. */
  @property({ attribute: false }) routeSeq = 0;
  // Whether the person has ≥1 device tracker in HA (D-04).
  // Forwarded from PersonsTab; gates the "HA home tracking" option.
  @property({ type: Boolean }) hasDeviceTrackers = false;
  // D-22 (fresh-install fix): guard so schedule seed fires at most once
  // per component instance (not on every config re-render).
  private _scheduleSeeded = false;
  /** Calendar window open, and what Save does. */
  @state() private _dialog: {
    heading: string;
    calendar?: Calendar;
    save: (calendar: Calendar) => void;
  } | null = null;
  // Calendars seen since the card exists (see calendarsToRestore).
  private _seenCalendars: Record<string, Calendar> = {};

  // Memoize days array — same pattern as global-settings-tab to prevent
  // time-bar drag-preview from clearing on status-only re-renders.
  private _lastSchedule: DailyProgram | undefined = undefined;
  private _cachedDays: Period[][] = [];
  private get _days(): Period[][] {
    const schedule = this.config?.schedule;
    if (schedule !== this._lastSchedule) {
      this._lastSchedule = schedule;
      this._cachedDays = programToDays(schedule);
    }
    return this._cachedDays;
  }

  // Memoized even-week days (D-13)
  private _lastScheduleEven: DailyProgram | undefined = undefined;
  private _cachedDaysEven: Period[][] = [];
  private get _daysEven(): Period[][] {
    const schedule = this.config?.schedule_even;
    if (schedule !== this._lastScheduleEven) {
      this._lastScheduleEven = schedule;
      this._cachedDaysEven = programToDays(schedule);
    }
    return this._cachedDaysEven;
  }

  // Memoized odd-week days (D-13)
  private _lastScheduleOdd: DailyProgram | undefined = undefined;
  private _cachedDaysOdd: Period[][] = [];
  private get _daysOdd(): Period[][] {
    const schedule = this.config?.schedule_odd;
    if (schedule !== this._lastScheduleOdd) {
      this._lastScheduleOdd = schedule;
      this._cachedDaysOdd = programToDays(schedule);
    }
    return this._cachedDaysOdd;
  }

  connectedCallback() {
    super.connectedCallback();
    // D-15 (updated): always collapsed by default
    this._expanded = false;
  }

  willUpdate(changedProperties: PropertyValues) {
    if (changedProperties.has("config")) {
      Object.assign(this._seenCalendars, this.config?.calendars);
    }
    // A route change no card toggle caused: only the URL card is open.
    if (changedProperties.has("routeSeq")) this._expanded = this.autoExpand;
  }

  updated(changedProperties: PropertyValues) {
    // D-09, D-10: recalculate active week from ISO parity on expand.
    if (changedProperties.has("_expanded") && this._expanded) {
      this._activeWeek = getWeekParity(new Date());
    }
    if (changedProperties.has("routeSeq") && this.autoExpand) {
      scrollCardIntoView(this);
    }
    // D-22: seed default schedule on fresh install when config first arrives.
    if (changedProperties.has("config")) {
      void this._seedScheduleIfNeeded();
    }
  }

  static styles = [
    chipStyles,
    sectionLabelStyles,
    selectStyles,
    expandIconStyles,
    scheduleHintStyles,
    floorGroupLabelStyles,
    css`
      :host {
        display: block;
      }

      ha-card {
        margin-bottom: 12px;
      }

      .card-header-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 12px 16px;
        cursor: pointer;
      }

      .card-header-left {
        display: flex;
        align-items: center;
        gap: 8px;
      }

      .person-name {
        font-size: 16px;
        font-weight: 600;
        color: var(--primary-text-color);
      }

      .mode-badge {
        display: inline-flex;
        align-items: center;
        padding: 2px 8px;
        border-radius: 12px;
        font-size: 12px;
        font-weight: 400;
      }

      .mode-badge.period {
        border: 1px solid var(--warning-color, #f57c00);
        color: var(--warning-color, #f57c00);
      }

      .mode-badge.scheduled {
        background: var(--secondary-background-color, #f5f5f5);
        color: var(--secondary-text-color, #757575);
      }

      .mode-badge.force-present {
        border: 1px solid var(--primary-color, #03a9f4);
        color: var(--primary-color, #03a9f4);
      }

      .mode-badge.force-absent {
        background: var(--secondary-background-color, #f5f5f5);
        color: var(--secondary-text-color, #757575);
      }

      .mode-badge.ha {
        background: var(--secondary-background-color, #f5f5f5);
        color: var(--secondary-text-color, #757575);
      }

      .mode-badge.calendar {
        background: var(--secondary-background-color, #f5f5f5);
        color: var(--secondary-text-color, #757575);
      }

      .presence-dot {
        font-size: 12px;
        line-height: 1;
      }

      .presence-dot.present {
        color: var(--success-color, #4caf50);
      }

      .presence-dot.absent {
        color: var(--secondary-text-color, #9e9e9e);
      }

      .card-content {
        padding: 0 16px 16px;
        border-top: 1px solid var(--divider-color, #e0e0e0);
      }

      .section-label {
        margin-top: 12px;
      }

      .select-wrapper {
        margin-bottom: 4px;
      }

      /* Presence schedule */
      .schedule-section {
        margin-top: 12px;
      }

      /* Reset row + button — matches zone-tab reset styling */
      .reset-row {
        display: flex;
        gap: 8px;
        margin-top: 8px;
        margin-bottom: 8px;
        justify-content: flex-end;
      }

      .mode-warning {
        display: block;
        margin: 6px 0 12px;
      }

      .calendar-row {
        display: flex;
        align-items: center;
        gap: 8px;
      }

      .calendar-name {
        flex: 1;
        min-width: 0;
      }

      .calendar-row .schedule-hint {
        margin: 0;
      }

      /* Wake-up advance row */
      .preheat-row {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-bottom: 4px;
      }

      .minutes {
        width: 140px;
      }

      /* Even/Odd week switcher (D-06, D-07) */
      .week-switcher {
        margin-bottom: 8px;
      }
    `,
  ];

  // -----------------------------------------------------------------------
  // Save handlers
  // -----------------------------------------------------------------------

  // D-22 (fresh-install fix): seed DEFAULT_SCHEDULE for a person that has
  // never had a schedule configured. Fires automatically when the config
  // property first arrives (via updated() above) — not only on user action.
  // Guard: _scheduleSeeded prevents repeated calls across re-renders.
  private async _seedScheduleIfNeeded(): Promise<void> {
    if (this._scheduleSeeded) return;
    if (!this.ws || !this.personId || !this.panel) return;
    const effectiveMode = this.config?.mode ?? PRESENCE_MODE_SCHEDULED;
    if (effectiveMode !== PRESENCE_MODE_SCHEDULED) return;
    const hasSchedule =
      !!this.config?.schedule &&
      Object.values(this.config.schedule).some((day) => day.length > 0);
    if (hasSchedule) return;
    this._scheduleSeeded = true;
    try {
      await this.ws.setPersonConfig(this.personId, {
        schedule: DEFAULT_SCHEDULE,
      });
      await this.panel.reloadConfig();
    } catch {
      // Non-fatal: reset flag so next config update retries.
      this._scheduleSeeded = false;
    }
  }

  private async _onModeChange(newMode: string) {
    if (!newMode) return;
    try {
      // D-22: seed default schedule when switching to Scheduled (no existing)
      const hasSchedule =
        !!this.config?.schedule &&
        Object.values(this.config.schedule).some((day) => day.length > 0);

      if (newMode === PRESENCE_MODE_SCHEDULED && !hasSchedule) {
        await this.ws.setPersonConfig(this.personId, {
          mode: newMode,
          schedule: DEFAULT_SCHEDULE,
        });
      } else {
        await this.ws.setPersonConfig(this.personId, { mode: newMode });
      }
      await this.panel.reloadConfig();
      this.panel.showToast("Saved", false);
    } catch {
      this.panel.showToast("Save failed — retrying...", true);
    }
  }

  private async _onRoomToggle(roomId: string, add: boolean) {
    const currentIds = [...(this.config?.room_ids ?? [])];
    const newIds = add
      ? currentIds.includes(roomId)
        ? currentIds
        : [...currentIds, roomId]
      : currentIds.filter((id) => id !== roomId);
    try {
      await this.ws.setPersonConfig(this.personId, { room_ids: newIds });
      await this.panel.reloadConfig();
      this.panel.showToast("Saved", false);
    } catch {
      this.panel.showToast("Save failed — retrying...", true);
    }
  }

  private async _onScheduleTypeChange(newType: "single" | "even_odd") {
    try {
      await this.ws.setPersonConfig(this.personId, {
        schedule_type: newType,
      });
      await this.panel.reloadConfig();
      this.panel.showToast("Saved", false);
    } catch {
      this.panel.showToast("Save failed — retrying...", true);
    }
  }

  private async _onResetSchedule() {
    // D-14, D-15: reset only the active week in even/odd mode.
    const isEvenOdd = (this.config.schedule_type ?? "single") === "even_odd";
    const field = isEvenOdd
      ? this._activeWeek === "even"
        ? "schedule_even"
        : "schedule_odd"
      : "schedule";
    try {
      await this.ws.setPersonConfig(this.personId, {
        [field]: DEFAULT_SCHEDULE,
      });
      await this.panel.reloadConfig();
      this.panel.showToast("Reset done", false);
    } catch {
      this.panel.showToast("Reset failed — retrying...", true);
    }
  }

  private async _onSchedulePeriodsChanged(e: CustomEvent) {
    const { dayIndex, periods } = e.detail as {
      dayIndex: number;
      periods: Period[];
    };
    e.stopPropagation();
    // D-11, D-12: write to the active week's schedule field only.
    const field = this._scheduleField();
    const program = this._withDay(field, dayIndex, periods);
    const restored = calendarsToRestore(
      program,
      this.config?.calendars ?? {},
      this._seenCalendars,
    );
    await this._savePerson({
      [field]: program,
      ...(Object.keys(restored).length ? { calendars: restored } : {}),
    });
  }

  // -----------------------------------------------------------------------
  // Calendars
  // -----------------------------------------------------------------------

  /** The schedule field the time bar shows. */
  private _scheduleField(): "schedule" | "schedule_even" | "schedule_odd" {
    if ((this.config?.schedule_type ?? "single") !== "even_odd") {
      return "schedule";
    }
    return this._activeWeek === "even" ? "schedule_even" : "schedule_odd";
  }

  /** `field`'s program with one day replaced. */
  private _withDay(
    field: "schedule" | "schedule_even" | "schedule_odd",
    dayIndex: number,
    periods: Period[],
  ): DailyProgram {
    const base: DailyProgram = this.config?.[field] ?? {
      mon: [],
      tue: [],
      wed: [],
      thu: [],
      fri: [],
      sat: [],
      sun: [],
    };
    return { ...base, [dayIndexToKey(dayIndex)]: periods };
  }

  private async _savePerson(config: Partial<PersonConfig>) {
    try {
      await this.ws.setPersonConfig(this.personId, config);
      await this.panel.reloadConfig();
      this.panel.showToast("Saved", false);
    } catch {
      this.panel.showToast("Save failed — retrying...", true);
    }
  }

  /** "New calendar…" chosen for a period: create it and assign it. */
  private _onCalendarNew(e: CustomEvent) {
    const { dayIndex, periods } = e.detail as {
      dayIndex: number;
      periods: Period[];
    };
    const field = this._scheduleField();
    this._dialog = {
      heading: "New calendar",
      save: (calendar) => {
        const id = newCalendarId();
        void this._savePerson({
          calendars: { [id]: calendar },
          [field]: this._withDay(field, dayIndex, assignCalendar(periods, id)),
        });
      },
    };
  }

  /** New calendar for the Calendar mode. */
  private _onModeCalendarNew() {
    this._dialog = {
      heading: "New calendar",
      save: (calendar) => {
        const id = newCalendarId();
        void this._savePerson({
          calendar_id: id,
          calendars: { [id]: calendar },
        });
      },
    };
  }

  private _onCalendarEdit(id: string, calendar: Calendar) {
    this._dialog = {
      heading: "Edit calendar",
      calendar,
      save: (changed) =>
        void this._savePerson({ calendars: { [id]: changed } }),
    };
  }

  private _renderCalendars() {
    const calendars = Object.entries(this.config?.calendars ?? {});
    if (calendars.length === 0) return "";
    return html`
      <div class="section-label">Calendars</div>
      ${calendars.map(
        ([id, calendar]) => html`
          <div class="calendar-row">
            <ha-icon icon="mdi:calendar"></ha-icon>
            <div class="calendar-name">
              ${calendar.name}
              <div class="schedule-hint">
                ${(this.panel.hass?.states[calendar.entity_id]?.attributes
                  ?.friendly_name as string | undefined) ?? calendar.entity_id}
                · ${calendar.event_means === "present" ? "present" : "absent"}
                during events
              </div>
            </div>
            ${haButton("Edit", () => this._onCalendarEdit(id, calendar), {
              icon: "mdi:pencil",
            })}
          </div>
        `,
      )}
    `;
  }

  private async _onPreheatChange(val: number) {
    if (Number.isInteger(val) && val >= 0 && val <= 480) {
      try {
        await this.ws.setPersonConfig(this.personId, {
          wakeup_advance_minutes: val,
        });
        await this.panel.reloadConfig();
        this.panel.showToast("Saved", false);
      } catch {
        this.panel.showToast("Save failed — retrying...", true);
      }
    }
  }

  // -----------------------------------------------------------------------
  // Helpers
  // -----------------------------------------------------------------------

  private _isCurrentlyPresent(): boolean {
    return this.status?.present_persons?.includes(this.personId) ?? false;
  }

  /**
   * Map floor ID to an MDI icon — same logic as zone-tab._getFloorIcon.
   * Uses panel.hass for floor metadata lookup.
   */
  private _getFloorIcon(fid: string): string {
    const floor = this.panel.hass?.floors?.[fid];
    if (floor?.icon) return floor.icon;
    const level = floor?.level ?? 0;
    if (level === -1) return "mdi:home-floor-negative-1";
    if (level < 0) return "mdi:home-floor-b";
    if (level === 1) return "mdi:home-floor-1";
    if (level === 2) return "mdi:home-floor-2";
    if (level === 3) return "mdi:home-floor-3";
    if (level > 3) return "mdi:home-floor-3";
    return "mdi:home-floor-0";
  }

  /**
   * Group assigned room choices by floor, floors sorted descending by level,
   * rooms alpha-sorted within each group. Floorless rooms go last.
   */
  private _getAssignedRoomGroups(
    currentRoomIds: string[],
  ): Array<{ floorId: string | null; floorName: string; rooms: RoomChoice[] }> {
    const assigned = this.roomChoices.filter((r) =>
      currentRoomIds.includes(r.id),
    );
    const floorGroups = new Map<
      string | null,
      { floorName: string; rooms: RoomChoice[] }
    >();
    for (const room of assigned) {
      if (!floorGroups.has(room.floorId)) {
        floorGroups.set(room.floorId, {
          floorName: room.secondary ?? "",
          rooms: [],
        });
      }
      floorGroups.get(room.floorId)!.rooms.push(room);
    }
    for (const entry of floorGroups.values()) {
      entry.rooms.sort((a, b) => a.name.localeCompare(b.name));
    }
    const sortedFloorIds = [...floorGroups.keys()]
      .filter((fid): fid is string => fid !== null)
      .sort(
        (a, b) =>
          (this.panel.hass?.floors?.[b]?.level ?? 0) -
          (this.panel.hass?.floors?.[a]?.level ?? 0),
      );
    const result: Array<{
      floorId: string | null;
      floorName: string;
      rooms: RoomChoice[];
    }> = sortedFloorIds.map((fid) => ({
      floorId: fid,
      floorName: floorGroups.get(fid)!.floorName,
      rooms: floorGroups.get(fid)!.rooms,
    }));
    const floorless = floorGroups.get(null);
    if (floorless?.rooms.length)
      result.push({ floorId: null, floorName: "", rooms: floorless.rooms });
    return result;
  }

  // -----------------------------------------------------------------------
  // Render
  // -----------------------------------------------------------------------

  private _getBadgeInfo(): { cls: string; text: string } {
    const mode = this.config?.mode ?? PRESENCE_MODE_SCHEDULED;
    switch (mode) {
      case PRESENCE_MODE_FORCE_PRESENT:
        return { cls: "force-present", text: "Force Present" };
      case PRESENCE_MODE_FORCE_ABSENT:
        return { cls: "force-absent", text: "Force Absent" };
      case PRESENCE_MODE_HA:
        return { cls: "ha", text: haOptionLabel(this.hasDeviceTrackers) };
      case PRESENCE_MODE_CALENDAR:
        return { cls: "calendar", text: "Calendar" };
      default:
        return { cls: "scheduled", text: "Scheduled" };
    }
  }

  /** Open this person in HA's settings (to link a device tracker). */
  private _editPersonInHa = () => {
    const slug = this.personId.replace(/^person\./, "");
    if (/^[\w-]+$/.test(slug)) navigateTo(`/config/person/edit/${slug}`);
  };
  render() {
    const { cls: badgeCls, text: badgeText } = this._getBadgeInfo();
    const periodBadge = personPeriodBadge(
      this.presencePeriods,
      this.personId,
      toLocalInput(new Date()),
      useAmPm(this.panel?.hass?.locale),
    );
    const currentMode = this.config?.mode ?? PRESENCE_MODE_SCHEDULED;
    const isScheduled = currentMode === PRESENCE_MODE_SCHEDULED;
    const isCalendar = currentMode === PRESENCE_MODE_CALENDAR;
    // Even/odd week rendering locals (D-01..D-15)
    const scheduleType = this.config?.schedule_type ?? "single";
    const isEvenOdd = scheduleType === "even_odd";
    const resetLabel = isEvenOdd
      ? this._activeWeek === "even"
        ? "Reset Even week to default"
        : "Reset Odd week to default"
      : "Reset to default";
    const currentRoomIds = this.config?.room_ids ?? [];
    const assignedGroups = this._getAssignedRoomGroups(currentRoomIds);
    const unassignedRooms = this.roomChoices.filter(
      (r) => !currentRoomIds.includes(r.id),
    );

    const renderChip = (room: RoomChoice) =>
      haItemChip(
        room.name,
        "mdi:home-outline",
        () => this.panel.navigateToRoom(room.id),
        () => void this._onRoomToggle(room.id, false),
      );

    return html`
      <ha-card>
        <div
          class="card-header-row"
          @click=${() => {
            this._expanded = !this._expanded;
            if (this._expanded) {
              this.panel.setExpanded("persons", this.personId);
            } else if (this.autoExpand) {
              this.panel.setExpanded("persons", null);
            }
          }}
        >
          <div class="card-header-left">
            <span
              class="presence-dot ${this._isCurrentlyPresent()
                ? "present"
                : "absent"}"
              title="Currently ${this._isCurrentlyPresent()
                ? "present"
                : "absent"}"
              >●</span
            >
            <span class="person-name">${this.personName}</span>
            <span class="mode-badge ${badgeCls}">${badgeText}</span>
            ${periodBadge
              ? html`<span class="mode-badge period">${periodBadge}</span>`
              : ""}
          </div>
          <ha-icon
            class="expand-icon ${this._expanded ? "expanded" : ""}"
            icon="mdi:chevron-down"
          ></ha-icon>
        </div>

        ${this._expanded
          ? html`
              <div class="card-content">
                <!-- 1. Presence mode selector -->
                <div
                  class="section-label"
                  title="How this person's presence is determined"
                >
                  Presence mode
                </div>
                <div class="select-wrapper">
                  ${haSelect(
                    this.panel.hass,
                    currentMode,
                    [
                      { value: PRESENCE_MODE_SCHEDULED, label: "Scheduled" },
                      {
                        value: PRESENCE_MODE_HA,
                        label: haOptionLabel(this.hasDeviceTrackers),
                      },
                      { value: PRESENCE_MODE_CALENDAR, label: "Calendar" },
                      {
                        value: PRESENCE_MODE_FORCE_PRESENT,
                        label: "Force Present",
                      },
                      {
                        value: PRESENCE_MODE_FORCE_ABSENT,
                        label: "Force Absent",
                      },
                    ],
                    (mode) => void this._onModeChange(mode),
                    { cls: "mode-select" },
                  )}
                </div>

                <!-- 2. Hint; a warning when HA tracking has no tracker -->
                ${currentMode === PRESENCE_MODE_HA && !this.hasDeviceTrackers
                  ? html`<ha-alert class="mode-warning" alert-type="warning">
                      ${presenceModeHint(currentMode, false)}
                      <ha-button
                        slot="action"
                        size="s"
                        appearance="plain"
                        @click=${this._editPersonInHa}
                        >Edit person</ha-button
                      >
                    </ha-alert>`
                  : html`<p class="schedule-hint">
                      ${isCalendar
                        ? "Presence determined by calendar events on the" +
                          " selected calendar."
                        : presenceModeHint(currentMode, this.hasDeviceTrackers)}
                    </p>`}

                <!-- 3. Calendar choice (Calendar mode only) -->
                ${isCalendar
                  ? html`
                      <div class="section-label">Calendar</div>
                      ${Object.keys(this.config?.calendars ?? {}).length
                        ? html`<div class="select-wrapper">
                            ${haSelect(
                              this.panel.hass,
                              this.config?.calendar_id ?? "",
                              Object.entries(this.config?.calendars ?? {}).map(
                                ([value, c]) => ({ value, label: c.name }),
                              ),
                              (id) =>
                                void this._savePerson({ calendar_id: id }),
                              { cls: "mode-select" },
                            )}
                          </div>`
                        : ""}
                      ${haButton(
                        "New calendar…",
                        () => this._onModeCalendarNew(),
                        { icon: "mdi:plus" },
                      )}
                      <div class="section-label">Wake-up advance</div>
                      <div class="preheat-row">
                        ${haNumber(
                          this.panel.hass,
                          this.config?.wakeup_advance_minutes ?? 60,
                          { min: 0, max: 480, step: 5, unit: "min" },
                          (val) => void this._onPreheatChange(val),
                          { cls: "minutes" },
                        )}
                      </div>
                      <p class="schedule-hint">
                        Minutes to start heating before your first calendar
                        event of the day.
                      </p>
                    `
                  : ""}

                <!-- 4. Presence schedule section (Scheduled mode only) -->
                ${isScheduled
                  ? html`
                      <div
                        class="section-label"
                        title="When this person is considered present"
                      >
                        Presence schedule
                      </div>
                      <div class="select-wrapper">
                        ${haSelect(
                          this.panel.hass,
                          scheduleType,
                          [
                            { value: "single", label: "Single week" },
                            { value: "even_odd", label: "Even / Odd weeks" },
                          ],
                          (type) =>
                            void this._onScheduleTypeChange(
                              type as "single" | "even_odd",
                            ),
                          { cls: "mode-select" },
                        )}
                      </div>
                      ${isEvenOdd
                        ? html`
                            <p class="schedule-hint">
                              Week ${getISOWeekNumber(new Date())} is currently
                              active (${getWeekParity(new Date())} week).
                            </p>
                            <ha-tab-group
                              class="week-switcher"
                              @wa-tab-show=${(e: CustomEvent) => {
                                const name = e.detail?.name;
                                if (name === "even" || name === "odd") {
                                  this._activeWeek = name;
                                }
                              }}
                            >
                              <ha-tab-group-tab
                                slot="nav"
                                panel="even"
                                .active=${live(this._activeWeek === "even")}
                                >Even</ha-tab-group-tab
                              >
                              <ha-tab-group-tab
                                slot="nav"
                                panel="odd"
                                .active=${live(this._activeWeek === "odd")}
                                >Odd</ha-tab-group-tab
                              >
                            </ha-tab-group>
                          `
                        : ""}
                      <div class="schedule-section">
                        <climate-manager-time-bar
                          mode="presence"
                          .days=${isEvenOdd
                            ? this._activeWeek === "even"
                              ? this._daysEven
                              : this._daysOdd
                            : this._days}
                          .calendars=${this.config?.calendars ?? {}}
                          @periods-changed=${this._onSchedulePeriodsChanged}
                          @calendar-new=${this._onCalendarNew}
                        ></climate-manager-time-bar>
                      </div>
                      <div class="reset-row">
                        ${haButton(
                          resetLabel,
                          () => void this._onResetSchedule(),
                        )}
                      </div>
                    `
                  : ""}
                ${this._renderCalendars()}

                <!-- 5. Room associations grouped by floor (D-14: moved last) -->
                <div
                  class="section-label"
                  title="Rooms heated by this person's presence"
                >
                  Room associations
                </div>
                ${assignedGroups.map(
                  (group) => html`
                    ${group.floorId !== null
                      ? html`<div class="floor-group-label">
                          <ha-icon
                            icon=${this._getFloorIcon(group.floorId)}
                          ></ha-icon
                          >${group.floorName}
                        </div>`
                      : ""}
                    <ha-chip-set class="chips"
                      >${group.rooms.map(renderChip)}</ha-chip-set
                    >
                  `,
                )}
                ${assignedGroups.length === 0
                  ? html`<div class="chips"></div>`
                  : ""}
                ${unassignedRooms.length > 0
                  ? html`
                      <div class="chips">
                        ${haAreaAdd(
                          this.panel.hass,
                          unassignedRooms.map((r) => r.id),
                          "Add room",
                          (id) => void this._onRoomToggle(id, true),
                        )}
                      </div>
                    `
                  : ""}
              </div>
            `
          : ""}
      </ha-card>
      ${this._dialog
        ? html`<climate-manager-calendar-dialog
            .hass=${this.panel.hass}
            .heading=${this._dialog.heading}
            .calendar=${this._dialog.calendar}
            @calendar-save=${(e: CustomEvent<{ calendar: Calendar }>) =>
              this._dialog?.save(e.detail.calendar)}
            @calendar-closed=${() => (this._dialog = null)}
          ></climate-manager-calendar-dialog>`
        : ""}
    `;
  }
}

customElements.define("climate-manager-person-card", PersonCard);

declare global {
  interface HTMLElementTagNameMap {
    "climate-manager-person-card": PersonCard;
  }
}
