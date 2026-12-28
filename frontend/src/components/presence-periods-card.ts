// SPDX-License-Identifier: MIT
/**
 * Climate Manager Panel — Presence & absence periods card (Global tab).
 *
 * Dated periods override each person's presence mode, from the start to
 * the return; rooms are pre-heated for the return. Persons can be picked
 * one by one only when a zone is in Time program & presences; otherwise a
 * period covers everyone, Time program zones included. Ended periods are
 * pruned by the backend.
 *
 * Controls are HA's own: ha-date-input / ha-time-input (they follow the
 * user profile's date format and 12/24-hour clock), a select ha-selector
 * and ha-button.
 */

import { LitElement, html, css, unsafeCSS } from "lit";
import { property, state } from "lit/decorators.js";
import { live } from "lit/directives/live.js";

import { chipStyles } from "../shared-styles.js";
import { haButton, haNumber, haSelect } from "../ha-controls.js";
import {
  covers,
  currentAndUpcoming,
  formatPeriodDate,
  hasPresenceZone,
  isLocalDateTime,
  joinLocal,
  overlappingPeriods,
  periodEndLabel,
  periodStatus,
  SETBACK_LABELS,
  selectionToPersonIds,
  splitLocal,
  suggestedSetback,
  toLocalInput,
  useAmPm,
} from "../presence-periods.js";
import type {
  AbsenceSetback,
  ClimateConfig,
  Hass,
  PresencePeriod,
  PresencePeriodKind,
  StatusPayload,
} from "../types.js";
import { PERIOD_COLORS } from "../types.js";
import type { WsClient } from "../ws-client.js";
import type { ClimateManagerPanel } from "../main.js";

interface PeriodDraft {
  periodId?: string;
  kind: PresencePeriodKind;
  start: string;
  end: string;
  /** Selected persons (all of them for everyone). */
  selected: string[];
  /** Chosen setback; unset follows suggestedSetback (the dates). */
  setback?: AbsenceSetback;
}

export class PresencePeriodsCard extends LitElement {
  @property({ attribute: false }) config!: ClimateConfig;
  @property({ attribute: false }) hass!: Hass;
  @property({ attribute: false }) ws!: WsClient;
  @property({ attribute: false }) panel!: ClimateManagerPanel;
  /** Live status: the rooms pre-heating for a period's return. */
  @property({ attribute: false }) status: StatusPayload | null = null;

  @state() private _draft: PeriodDraft | null = null;
  @state() private _saving = false;

  static styles = [
    chipStyles,
    css`
      :host {
        display: block;
      }

      ha-card {
        margin-bottom: 16px;
      }

      .card-header {
        padding: 16px 16px 0;
        font-size: 16px;
        font-weight: 600;
        line-height: 1.2;
        color: var(--primary-text-color);
      }

      .card-content {
        padding: 16px;
      }

      .preheat-return {
        margin-top: 16px;
      }
      .preheat-return .hint {
        margin: 4px 0 0;
      }
      .hint {
        margin: 0 0 12px;
        font-size: 13px;
        color: var(--secondary-text-color);
      }

      .period-row {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 8px 0;
        border-bottom: 1px solid var(--divider-color);
        font-size: 14px;
      }

      /* Wraps on a small screen; the actions keep their column. */
      .period-main {
        flex: 1;
        min-width: 0;
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 4px 8px;
      }

      .actions {
        display: flex;
        flex-shrink: 0;
      }

      .nowrap {
        white-space: nowrap;
      }

      .status {
        flex-basis: 100%;
        font-size: 13px;
        color: var(--primary-color);
      }

      .status .preheat {
        color: ${unsafeCSS(PERIOD_COLORS.preheat)};
      }

      .period-row:last-of-type {
        border-bottom: none;
      }

      .kind {
        font-size: 12px;
        font-weight: 600;
        padding: 2px 8px;
        border-radius: 10px;
        color: #fff;
        background: var(--secondary-text-color, #9e9e9e);
      }

      .kind.present {
        background: var(--success-color, #43a047);
      }

      .kind.active {
        outline: 2px solid var(--primary-color);
      }

      .dates {
        color: var(--primary-text-color);
      }

      .who {
        color: var(--secondary-text-color);
        font-size: 13px;
      }

      .editor {
        margin-top: 12px;
        padding: 12px;
        border: 1px solid var(--divider-color);
        border-radius: 8px;
      }

      .field {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        margin-bottom: 10px;
        font-size: 14px;
      }

      .when {
        display: flex;
        align-items: flex-start;
        gap: 4px;
        flex-wrap: wrap;
        justify-content: flex-end;
      }

      ha-date-input,
      .kind-select {
        min-width: 150px;
      }

      .persons-head {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-bottom: 8px;
        font-size: 14px;
      }

      .persons-head span {
        flex: 1;
      }

      .chips {
        margin-bottom: 12px;
      }

      .actions {
        display: flex;
        justify-content: flex-end;
        gap: 8px;
      }
    `,
  ];

  /** Every known person: HA person.* entities and configured ones. */
  private _personIds(): string[] {
    const fromHass = Object.keys(this.hass?.states ?? {}).filter((id) =>
      id.startsWith("person."),
    );
    const ids = [
      ...new Set([...fromHass, ...Object.keys(this.config?.persons ?? {})]),
    ];
    return ids.sort((a, b) =>
      this._personName(a).localeCompare(this._personName(b)),
    );
  }

  private _personName(personId: string): string {
    const name = this.hass?.states[personId]?.attributes?.friendly_name;
    if (typeof name === "string" && name) return name;
    return personId
      .replace(/^person\./, "")
      .replace(/_/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase());
  }

  private _who(period: PresencePeriod): string {
    if (!period.person_ids) return "Everyone";
    return period.person_ids.map((id) => this._personName(id)).join(", ");
  }

  /** The saved periods the draft would collide with. */
  private _conflicts(draft: PeriodDraft): PresencePeriod[] {
    const personIds = hasPresenceZone(this.config)
      ? selectionToPersonIds(draft.selected, this._personIds())
      : undefined;
    return overlappingPeriods(this.config.presence_periods, {
      periodId: draft.periodId,
      start: draft.start,
      end: draft.end,
      personIds,
    });
  }

  private _renderConflicts(conflicts: PresencePeriod[]) {
    const amPm = useAmPm(this.hass?.locale);
    return html`
      <ha-alert alert-type="error" title="Conflicts with another period">
        ${conflicts.map(
          (p) =>
            html`<div>
              ${this._kindLabel(p)}, ${formatPeriodDate(p.start, amPm)} →
              ${formatPeriodDate(p.end, amPm)} (${this._who(p)})
            </div>`,
        )}
      </ha-alert>
    `;
  }

  private _onAdd() {
    const now = new Date();
    this._draft = {
      kind: "absent",
      start: toLocalInput(now),
      end: "",
      selected: this._personIds(),
    };
  }

  private _onEdit(period: PresencePeriod) {
    const all = this._personIds();
    this._draft = {
      periodId: period.id,
      kind: period.kind,
      start: period.start,
      end: period.end,
      selected: all.filter((id) => covers(period, id)),
      // A stored absence of everyone keeps its setback (Reduced if none).
      setback:
        period.kind === "absent" && !period.person_ids
          ? period.setback ?? "reduced"
          : undefined,
    };
  }

  private async _onDelete(period: PresencePeriod) {
    try {
      await this.ws.deletePresencePeriod(period.id);
      await this.panel.reloadConfig();
      this.panel.showToast("Period deleted", false);
    } catch (err) {
      this.panel.showToast(`Delete failed: ${this._message(err)}`, true);
    }
  }

  private _message(err: unknown): string {
    if (err && typeof err === "object" && "message" in err) {
      return String((err as { message: unknown }).message);
    }
    return String(err);
  }

  /** True when the draft covers everyone (all persons, or no choice). */
  private _everyone(draft: PeriodDraft): boolean {
    if (!hasPresenceZone(this.config)) return true;
    return (
      selectionToPersonIds(draft.selected, this._personIds()) === undefined
    );
  }

  /** The setback to save, undefined when the draft has none. */
  private _setback(draft: PeriodDraft): AbsenceSetback | undefined {
    if (draft.kind !== "absent" || !this._everyone(draft)) return undefined;
    return draft.setback ?? suggestedSetback(draft.start, draft.end);
  }

  private _update(patch: Partial<PeriodDraft>) {
    if (this._draft) this._draft = { ...this._draft, ...patch };
  }

  private _toggle(personId: string) {
    if (!this._draft) return;
    const selected = this._draft.selected.includes(personId)
      ? this._draft.selected.filter((id) => id !== personId)
      : [...this._draft.selected, personId];
    this._update({ selected });
  }

  private async _onSave() {
    const draft = this._draft;
    if (!draft) return;
    const endName = periodEndLabel(draft.kind).toLowerCase();
    if (!isLocalDateTime(draft.start) || !isLocalDateTime(draft.end)) {
      const article = draft.kind === "absent" ? "a" : "an";
      this.panel.showToast(`Enter a start and ${article} ${endName}`, true);
      return;
    }
    if (draft.end <= draft.start) {
      this.panel.showToast(`The ${endName} must follow the start`, true);
      return;
    }
    const pickPersons = hasPresenceZone(this.config);
    if (pickPersons && draft.selected.length === 0) {
      this.panel.showToast("Select at least one person", true);
      return;
    }
    this._saving = true;
    try {
      await this.ws.setPresencePeriod({
        periodId: draft.periodId,
        kind: draft.kind,
        start: draft.start,
        end: draft.end,
        personIds: pickPersons
          ? selectionToPersonIds(draft.selected, this._personIds())
          : undefined,
        setback: this._setback(draft),
      });
      this._draft = null;
      await this.panel.reloadConfig();
      this.panel.showToast("Saved", false);
    } catch (err) {
      this.panel.showToast(`Save failed: ${this._message(err)}`, true);
    } finally {
      this._saving = false;
    }
  }

  private async _savePreheatReturn(hours: number) {
    try {
      await this.ws.setPreheatReturn(Math.round(hours * 60));
      await this.panel.reloadConfig();
      this.panel.showToast("Saved", false);
    } catch (err) {
      this.panel.showToast(`Save failed: ${this._message(err)}`, true);
    }
  }

  private _renderPreheatReturn() {
    const minutes = this.config?.preheat_return_max_lead_minutes ?? 720;
    return html`
      <div class="preheat-return">
        ${haNumber(
          this.hass,
          minutes / 60,
          { min: 1, max: 48, step: 1, unit: "h" },
          (hours) => void this._savePreheatReturn(hours),
          { label: "Max pre-heat before a return" },
        )}
        <p class="hint">
          After an absence of everyone, rooms with pre-heat start heating this
          long before the end at the earliest.
        </p>
      </div>
    `;
  }

  private _renderPersons(draft: PeriodDraft) {
    const all = this._personIds();
    return html`
      <div class="persons-head">
        <span>Persons</span>
        ${haButton("All", () => this._update({ selected: all }))}
        ${haButton("None", () => this._update({ selected: [] }))}
      </div>
      <ha-chip-set class="chips">
        ${all.map(
          (id) => html`
            <ha-filter-chip
              .label=${this._personName(id)}
              .selected=${live(draft.selected.includes(id))}
              @click=${() => this._toggle(id)}
            ></ha-filter-chip>
          `,
        )}
      </ha-chip-set>
    `;
  }

  private _renderKind(kind: PresencePeriodKind) {
    const onKind = (value: string) => {
      if (value === "absent" || value === "present") {
        this._update({ kind: value });
      }
    };
    return haSelect(
      this.hass,
      kind,
      [
        { value: "absent", label: "Absence" },
        { value: "present", label: "Presence" },
      ],
      onKind,
      { cls: "kind-select" },
    );
  }

  private _renderSetback(setback: AbsenceSetback) {
    const onSetback = (value: string) => {
      if (value === "reduced" || value === "frost_protection") {
        this._update({ setback: value });
      }
    };
    return html`
      <div class="field">
        <span>Setback</span>
        ${haSelect(
          this.hass,
          setback,
          [
            { value: "reduced", label: SETBACK_LABELS.reduced },
            {
              value: "frost_protection",
              label: SETBACK_LABELS.frost_protection,
            },
          ],
          onSetback,
          { cls: "kind-select" },
        )}
      </div>
    `;
  }

  /** A date and a time, joined as a local "YYYY-MM-DDTHH:MM". */
  private _renderWhen(
    label: string,
    value: string,
    onChange: (value: string) => void,
  ) {
    const { date, time } = splitLocal(value);
    const changed = (e: Event) => (e as CustomEvent).detail?.value ?? "";
    return html`
      <div class="field">
        <span>${label}</span>
        <div class="when">
          <ha-date-input
            .locale=${this.hass.locale}
            .value=${date || undefined}
            accessible-label=${`${label} date`}
            @value-changed=${(e: Event) =>
              onChange(joinLocal(changed(e), time))}
          ></ha-date-input>
          <ha-time-input
            .locale=${this.hass.locale}
            .value=${time || undefined}
            accessible-label=${`${label} time`}
            @value-changed=${(e: Event) =>
              onChange(joinLocal(date, changed(e)))}
          ></ha-time-input>
        </div>
      </div>
    `;
  }

  private _renderEditor(draft: PeriodDraft) {
    const pickPersons = hasPresenceZone(this.config);
    const setback = this._setback(draft);
    const conflicts = this._conflicts(draft);
    return html`
      <div class="editor">
        <div class="field">
          <span>Type</span>
          ${this._renderKind(draft.kind)}
        </div>
        ${this._renderWhen("Start", draft.start, (start) =>
          this._update({ start }),
        )}
        ${this._renderWhen(periodEndLabel(draft.kind), draft.end, (end) =>
          this._update({ end }),
        )}
        ${pickPersons
          ? this._renderPersons(draft)
          : html`<p class="hint">Everyone</p>`}
        ${setback ? this._renderSetback(setback) : ""}
        ${conflicts.length ? this._renderConflicts(conflicts) : ""}
        <div class="actions">
          ${haButton("Cancel", () => (this._draft = null))}
          ${haButton("Save", () => void this._onSave(), {
            appearance: "accent",
            disabled: this._saving || conflicts.length > 0,
          })}
        </div>
      </div>
    `;
  }

  /** "Away", "Away · Frost protection" or "Home". */
  private _kindLabel(period: PresencePeriod): string {
    if (period.kind !== "absent") return "Home";
    return period.setback === "frost_protection"
      ? `Away · ${SETBACK_LABELS.frost_protection}`
      : "Away";
  }

  /** "In progress", and the rooms pre-heating for the return. */
  private _renderStatus(period: PresencePeriod, now: string) {
    const status = periodStatus(
      period,
      now,
      this.status?.rooms_status,
      (areaId) => this.hass?.areas?.[areaId]?.name ?? areaId,
    );
    if (!status) return "";
    const rooms = status.preheating.join(", ");
    const preheat = rooms
      ? html` ·
          <span class="preheat">Pre-heating for the return: ${rooms}</span>`
      : "";
    return html`<div class="status">In progress${preheat}</div>`;
  }

  private _renderPeriod(period: PresencePeriod, now: string, amPm: boolean) {
    const active = period.start <= now;
    const restrictedNoEffect =
      !!period.person_ids && !hasPresenceZone(this.config);
    return html`
      <div class="period-row">
        <div class="period-main">
          <span class="kind ${period.kind} ${active ? "active" : ""}">
            ${this._kindLabel(period)}
          </span>
          <span class="dates">
            <span class="nowrap"
              >${formatPeriodDate(period.start, amPm)} →</span
            >
            <span class="nowrap">${formatPeriodDate(period.end, amPm)}</span>
          </span>
          <span class="who">
            ${this._who(period)}
            ${restrictedNoEffect
              ? html` — no effect without a Time program & presences zone`
              : ""}
          </span>
          ${this._renderStatus(period, now)}
        </div>
        <div class="actions">
          <ha-icon-button
            title="Edit"
            .label=${"Edit"}
            @click=${() => this._onEdit(period)}
            ><ha-icon icon="mdi:pencil"></ha-icon
          ></ha-icon-button>
          <ha-icon-button
            title="Delete"
            .label=${"Delete"}
            @click=${() => this._onDelete(period)}
            ><ha-icon icon="mdi:delete"></ha-icon
          ></ha-icon-button>
        </div>
      </div>
    `;
  }

  render() {
    const now = toLocalInput(new Date());
    const periods = currentAndUpcoming(this.config?.presence_periods, now);
    const amPm = useAmPm(this.hass?.locale);
    return html`
      <ha-card>
        <div class="card-header">Presence &amp; absence periods</div>
        <div class="card-content">
          <p class="hint">
            A period overrides the presence mode from its start to its end;
            after an absence, rooms with pre-heat are warm on return.
            ${hasPresenceZone(this.config)
              ? ""
              : html`No zone uses Time program &amp; presences: a period applies
                to everyone, Time program zones included (Reduced or Frost
                protection while away).`}
          </p>
          ${periods.map((p) => this._renderPeriod(p, now, amPm))}
          ${this._draft
            ? this._renderEditor(this._draft)
            : haButton("Add period", () => this._onAdd(), {
                appearance: "accent",
              })}
          ${this._renderPreheatReturn()}
        </div>
      </ha-card>
    `;
  }
}

customElements.define(
  "climate-manager-presence-periods-card",
  PresencePeriodsCard,
);

declare global {
  interface HTMLElementTagNameMap {
    "climate-manager-presence-periods-card": PresencePeriodsCard;
  }
}
