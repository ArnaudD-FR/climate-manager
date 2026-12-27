// SPDX-License-Identifier: MIT
/**
 * Climate Manager Panel — window to create or edit a person's calendar.
 *
 * Emits "calendar-save" { calendar } on Save, then "calendar-closed" once
 * the dialog is gone (Save, Cancel, Escape or outside click). Never calls
 * WebSocket.
 */

import { LitElement, html, css } from "lit";
import { property, state } from "lit/decorators.js";

import { haEntity, haSelect } from "../ha-controls.js";
import type { Calendar, Hass } from "../types.js";

export class ClimateManagerCalendarDialog extends LitElement {
  @property({ attribute: false }) hass!: Hass;
  @property({ type: String }) heading = "";
  /** The calendar edited; absent for a new one. */
  @property({ attribute: false }) calendar?: Calendar;

  @state() private _draft: Calendar = {
    name: "",
    entity_id: "",
    event_means: "absent",
  };
  @state() private _open = true;

  static styles = css`
    .field {
      display: block;
      width: 100%;
      margin-bottom: 12px;
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    if (this.calendar) this._draft = { ...this.calendar };
  }

  private _patch(patch: Partial<Calendar>) {
    this._draft = { ...this._draft, ...patch };
  }

  private _friendlyName(entityId: string): string {
    const name = this.hass?.states[entityId]?.attributes?.friendly_name;
    return typeof name === "string" ? name : entityId;
  }

  private _onEntity(entityId: string) {
    const { name, entity_id } = this._draft;
    // Propose the entity's name unless the user typed their own.
    const proposed = !name || name === this._friendlyName(entity_id);
    this._patch({
      entity_id: entityId,
      ...(proposed && entityId ? { name: this._friendlyName(entityId) } : {}),
    });
  }

  private _onName = (e: Event) => {
    this._patch({ name: (e.target as HTMLInputElement).value ?? "" });
  };

  private _onSave() {
    const calendar = { ...this._draft };
    calendar.name = calendar.name.trim();
    if (calendar.gap_handling !== "threshold") {
      delete calendar.gap_threshold_minutes;
    } else {
      calendar.gap_threshold_minutes ??= 30;
    }
    this.dispatchEvent(
      new CustomEvent("calendar-save", { detail: { calendar } }),
    );
    this._open = false;
  }

  // Menus inside the dialog fire "closed" too: only the dialog's counts.
  private _onClosed = (e: Event) => {
    if (e.target !== e.currentTarget) return;
    this.dispatchEvent(new CustomEvent("calendar-closed"));
  };

  render() {
    const draft = this._draft;
    const gap = draft.gap_handling ?? "exact";
    const entityIds = Object.keys(this.hass?.states ?? {})
      .filter((id) => id.startsWith("calendar."))
      .sort();

    return html`
      <ha-dialog
        .open=${this._open}
        header-title=${this.heading}
        @closed=${this._onClosed}
      >
        ${entityIds.length === 0
          ? html`<ha-alert alert-type="warning">
              No calendar entities found in Home Assistant.
            </ha-alert>`
          : haEntity(
              this.hass,
              draft.entity_id,
              { include_entities: entityIds },
              (id) => this._onEntity(id),
              { cls: "field", label: "Calendar entity" },
            )}
        <ha-input
          class="field"
          .label=${"Name"}
          .value=${draft.name}
          @input=${this._onName}
          @change=${this._onName}
        ></ha-input>
        ${haSelect(
          this.hass,
          draft.event_means,
          [
            { value: "absent", label: "Absent during events" },
            { value: "present", label: "Present during events" },
          ],
          (v) => this._patch({ event_means: v as Calendar["event_means"] }),
          { cls: "field", label: "Event means" },
        )}
        ${haSelect(
          this.hass,
          gap,
          [
            { value: "exact", label: "Return home between events" },
            {
              value: "day_span",
              label: "Absent all day (first to last event)",
            },
            { value: "threshold", label: "Return home in long gaps only" },
          ],
          (v) => this._patch({ gap_handling: v as Calendar["gap_handling"] }),
          { cls: "field", label: "Gap handling" },
        )}
        ${gap === "threshold"
          ? html`<ha-selector
              class="field"
              .hass=${this.hass}
              .selector=${{
                number: {
                  mode: "box",
                  min: 0,
                  max: 480,
                  step: 5,
                  unit_of_measurement: "min",
                },
              }}
              .value=${draft.gap_threshold_minutes ?? 30}
              .label=${"Minimum gap to return home"}
              @value-changed=${(e: CustomEvent<{ value?: number }>) =>
                this._patch({ gap_threshold_minutes: e.detail.value })}
            ></ha-selector>`
          : ""}
        <ha-dialog-footer slot="footer">
          <ha-button
            slot="secondaryAction"
            appearance="plain"
            @click=${() => (this._open = false)}
            >Cancel</ha-button
          >
          <ha-button
            slot="primaryAction"
            ?disabled=${!draft.entity_id}
            @click=${this._onSave}
            >Save</ha-button
          >
        </ha-dialog-footer>
      </ha-dialog>
    `;
  }
}

customElements.define(
  "climate-manager-calendar-dialog",
  ClimateManagerCalendarDialog,
);
