// SPDX-License-Identifier: MIT
/**
 * Stubs of the HA elements the panel renders, for the docs screenshot
 * harnesses (test-harness.html, use-cases/_harness.html): first the base
 * elements HA always defines (ha-icon, ha-card…), then the lazy-loaded ones.
 * Each renders a native equivalent and fires the events the panel listens
 * to, like HA.
 *
 * Loaded before panel.js, so the panel's loader (ha-elements.ts) finds
 * every tag defined and returns at once.
 */

/* global customElements, HTMLElement, CustomEvent, Event, document */

// --- Base elements -------------------------------------------------------

customElements.define(
  "ha-icon",
  class extends HTMLElement {
    static get observedAttributes() {
      return ["icon"];
    }
    constructor() {
      super();
      // Shadow DOM isolates SVG content from Lit's light-DOM template markers.
      // Rendering into light DOM displaces Lit ChildPart comment nodes, causing
      // cascading insertBefore failures on subsequent re-renders.
      const root = this.attachShadow({ mode: "open" });
      const style = document.createElement("style");
      style.textContent =
        ":host{display:inline-flex;align-items:center;" +
        "justify-content:center;width:24px;height:24px;flex-shrink:0;" +
        "color:var(--state-icon-color,#44739e)}svg{fill:currentColor}";
      root.appendChild(style);
    }
    connectedCallback() {
      this._render();
    }
    attributeChangedCallback() {
      this._render();
    }
    _render() {
      const iconAttr = this.getAttribute("icon") || "";
      const name = iconAttr.startsWith("mdi:") ? iconAttr.slice(4) : iconAttr;
      const key =
        "mdi" +
        name
          .split("-")
          .map((s) => s.charAt(0).toUpperCase() + s.slice(1))
          .join("");
      const pathData = window.__MDI__?.[key];
      const root = this.shadowRoot;
      const existing = root.querySelector("svg");
      if (existing) existing.remove();
      if (pathData) {
        const svg = document.createElementNS(
          "http://www.w3.org/2000/svg",
          "svg",
        );
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("width", "24");
        svg.setAttribute("height", "24");
        const path = document.createElementNS(
          "http://www.w3.org/2000/svg",
          "path",
        );
        path.setAttribute("d", pathData);
        svg.appendChild(path);
        root.appendChild(svg);
      } else {
        const span = document.createElement("span");
        span.style.fontSize = "16px";
        span.textContent = "●";
        root.appendChild(span);
      }
    }
  },
);

customElements.define(
  "ha-icon-button",
  class extends HTMLElement {
    connectedCallback() {
      Object.assign(this.style, {
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        cursor: "pointer",
        padding: "8px",
        borderRadius: "50%",
        minWidth: "40px",
        minHeight: "40px",
        color: "var(--secondary-text-color)",
      });
    }
  },
);

// ha-card — renders as a styled card container (HA's Material card)
customElements.define(
  "ha-card",
  class extends HTMLElement {
    connectedCallback() {
      Object.assign(this.style, {
        display: "block",
        background: "var(--ha-card-background, #fff)",
        borderRadius: "var(--ha-card-border-radius, 12px)",
        boxShadow: "var(--ha-card-box-shadow, 0 2px 4px rgba(0,0,0,0.12))",
        overflow: "hidden",
      });
    }
  },
);

customElements.define(
  "ha-circular-progress",
  class extends HTMLElement {
    connectedCallback() {
      this.textContent = "⟳";
      Object.assign(this.style, {
        display: "inline-block",
        fontSize: "24px",
        color: "var(--primary-color)",
        animation: "spin 1s linear infinite",
      });
    }
  },
);

customElements.define(
  "ha-switch",
  class extends HTMLElement {
    constructor() {
      super();
      const root = this.attachShadow({ mode: "open" });
      root.innerHTML = `
      <style>
        :host{display:inline-flex;align-items:center;
              cursor:pointer;vertical-align:middle}
        .track{position:relative;width:36px;height:14px;
               background:#bdbdbd;border-radius:7px;
               transition:background .2s}
        :host([checked]) .track{background:#90caf9}
        .thumb{position:absolute;top:-3px;left:-1px;width:20px;
               height:20px;border-radius:50%;background:#fafafa;
               box-shadow:0 2px 4px rgba(0,0,0,.4);
               transition:transform .15s,background .15s}
        :host([checked]) .thumb{transform:translateX(18px);
                                background:var(--primary-color,#03a9f4)}
      </style>
      <div class="track"><div class="thumb"></div></div>`;
    }
    connectedCallback() {
      this.addEventListener("click", () => {
        this.checked = !this.checked;
        this.dispatchEvent(new Event("change", { bubbles: true }));
      });
    }
    get checked() {
      return this.hasAttribute("checked");
    }
    set checked(v) {
      v ? this.setAttribute("checked", "") : this.removeAttribute("checked");
    }
  },
);

// --- Lazy-loaded elements ------------------------------------------------

const fire = (el, type, detail) =>
  el.dispatchEvent(
    new CustomEvent(type, { detail, bubbles: true, composed: true }),
  );

/** Base: shadow root re-rendered whenever a stub property is set. */
class Stub extends HTMLElement {
  static props = [];
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    for (const prop of this.constructor.props) {
      let value = this[prop];
      Object.defineProperty(this, prop, {
        get: () => value,
        set: (v) => {
          value = v;
          if (this.isConnected) this.render();
        },
      });
    }
  }
  connectedCallback() {
    this.render();
  }
  render() {}
}

const CONTROL_CSS = `font:inherit;font-size:14px;color:var(--primary-text-color);
  background:var(--card-background-color);border:1px solid
  var(--divider-color);border-radius:4px;padding:6px 8px;`;

customElements.define(
  "ha-alert",
  class extends Stub {
    render() {
      const type = this.getAttribute("alert-type") || "info";
      const color =
        {
          error: "var(--error-color)",
          warning: "#f57c00",
          success: "var(--success-color)",
        }[type] || "var(--primary-color)";
      this.shadowRoot.innerHTML = `<div style="border-left:4px solid
        ${color};padding:8px 12px;margin:4px 0;font-size:14px;
        background:rgba(0,0,0,0.03)">${
          this.title ? `<b>${this.title}</b>` : ""
        }<slot></slot></div>`;
    }
  },
);

customElements.define(
  "ha-button",
  class extends Stub {
    static observedAttributes = ["disabled"];
    attributeChangedCallback() {
      if (this.isConnected) this.render();
    }
    render() {
      const disabled = this.hasAttribute("disabled");
      const accent = this.getAttribute("appearance") === "accent";
      const danger = this.getAttribute("variant") === "danger";
      const color = danger ? "var(--error-color)" : "var(--primary-color)";
      this.shadowRoot.innerHTML = `<button ${disabled ? "disabled" : ""}
        style="font:inherit;font-size:14px;font-weight:500;cursor:pointer;
        border:none;border-radius:18px;padding:6px 14px;
        background:${accent ? color : "transparent"};
        color:${accent ? "#fff" : color};
        opacity:${disabled ? 0.5 : 1}">
        <slot name="start"></slot><slot></slot></button>`;
    }
  },
);

customElements.define(
  "ha-chip-set",
  class extends Stub {
    render() {
      this.shadowRoot.innerHTML = `<div style="display:flex;flex-wrap:wrap;
        gap:8px"><slot></slot></div>`;
    }
  },
);

/** Chips: outlined pill, icon slot, label; input chips get a ×. */
class Chip extends Stub {
  static props = ["label", "selected", "removable"];
  render() {
    const removable = this.removable ?? this.localName === "ha-input-chip";
    const selected = this.selected;
    this.shadowRoot.innerHTML = `<span style="display:inline-flex;
      align-items:center;gap:4px;height:32px;padding:0 12px;
      border-radius:16px;font-size:14px;cursor:pointer;
      border:1px solid var(--divider-color);
      background:${selected ? "rgba(3,169,244,0.18)" : "transparent"};
      color:var(--primary-text-color)"><slot name="icon"></slot>
      ${selected && this.localName === "ha-filter-chip" ? "✓ " : ""}
      ${this.label ?? ""}<slot></slot><slot name="trailing-icon"></slot>
      ${
        removable ? '<span class="remove" style="margin-left:4px">×</span>' : ""
      }
      </span>`;
    this.shadowRoot.querySelector(".remove")?.addEventListener("click", (e) => {
      e.stopPropagation();
      fire(this, "remove");
    });
  }
}
customElements.define("ha-input-chip", class extends Chip {});
customElements.define("ha-assist-chip", class extends Chip {});
customElements.define(
  "ha-filter-chip",
  class extends Chip {
    connectedCallback() {
      super.connectedCallback();
      this.addEventListener(
        "click",
        () => {
          this.selected = !this.selected;
        },
        { capture: true },
      );
    }
  },
);

/** ha-dialog: a centred box over a scrim while open. */
customElements.define(
  "ha-dialog",
  class extends Stub {
    static props = ["open"];
    render() {
      const title = this.getAttribute("header-title") || "";
      this.shadowRoot.innerHTML = this.open
        ? `<div style="position:fixed;inset:0;z-index:100;
            display:flex;align-items:center;justify-content:center;
            background:rgba(0,0,0,0.4)">
            <div style="width:min(560px,92vw);padding:24px;
              border-radius:24px;background:var(--card-background-color)">
              <h2 style="margin:0 0 16px;font-size:20px">${title}</h2>
              <slot></slot><slot name="footer"></slot></div></div>`
        : "";
      if (!this.open && this._wasOpen) fire(this, "closed");
      this._wasOpen = this.open;
    }
  },
);
customElements.define(
  "ha-dialog-footer",
  class extends Stub {
    render() {
      this.shadowRoot.innerHTML = `<div style="display:flex;gap:12px;
        justify-content:flex-end"><slot name="secondaryAction"></slot>
        <slot name="primaryAction"></slot></div>`;
    }
  },
);

/** The field label HA's controls show, as markup ("" without one). */
const fieldLabel = (label) =>
  label
    ? `<div style="font-size:12px;color:var(--secondary-text-color);
        margin-bottom:2px">${label}</div>`
    : "";

/** A native input firing value-changed, for date / time / text. */
class NativeInput extends Stub {
  static props = ["value", "label"];
  static type = "text";
  render() {
    this.shadowRoot.innerHTML = `${fieldLabel(this.label)}<input
      type="${this.constructor.type}" style="${CONTROL_CSS}" />`;
    const input = this.shadowRoot.querySelector("input");
    const value = (this.value ?? "").toString();
    input.value = this.constructor.type === "time" ? value.slice(0, 5) : value;
    input.addEventListener("change", () => {
      this.value = input.value;
      fire(this, "value-changed", { value: input.value });
      this.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }
}
customElements.define(
  "ha-date-input",
  class extends NativeInput {
    static type = "date";
  },
);
customElements.define(
  "ha-time-input",
  class extends NativeInput {
    static type = "time";
  },
);
customElements.define("ha-input", class extends NativeInput {});

/** ha-selector: native control per selector type. */
customElements.define(
  "ha-selector",
  class extends Stub {
    static props = [
      "hass",
      "selector",
      "value",
      "label",
      "placeholder",
      "disabled",
    ];
    render() {
      const selector = this.selector || {};
      const [type] = Object.keys(selector);
      const config = selector[type] || {};
      const root = this.shadowRoot;
      const emit = (value) => fire(this, "value-changed", { value });
      if (type === "boolean") {
        root.innerHTML = `<input type="checkbox" ${
          this.value ? "checked" : ""
        } />`;
        root.querySelector("input").onchange = (e) => emit(e.target.checked);
        return;
      }
      if (type === "number") {
        const unit = config.unit_of_measurement || "";
        root.innerHTML = `${fieldLabel(
          this.label,
        )}<span style="display:inline-flex;
          align-items:center;gap:4px"><input type="number"
          style="${CONTROL_CSS}width:80px" />${unit}</span>`;
        const input = root.querySelector("input");
        input.value = this.value ?? "";
        input.oninput = () =>
          emit(input.value === "" ? undefined : Number(input.value));
        return;
      }
      let options = [];
      if (type === "select") {
        options = (config.options || []).map((o) =>
          typeof o === "string" ? { value: o, label: o } : o,
        );
      } else if (type === "entity") {
        const ids =
          config.include_entities || Object.keys(this.hass?.states || {});
        options = ids.map((id) => ({
          value: id,
          label: this.hass?.states?.[id]?.attributes?.friendly_name || id,
        }));
        options.unshift({ value: "", label: this.placeholder || "" });
      }
      root.innerHTML = `${fieldLabel(this.label)}<select
        style="${CONTROL_CSS}"></select>`;
      const select = root.querySelector("select");
      for (const o of options) {
        const opt = document.createElement("option");
        opt.value = o.value;
        opt.textContent = o.label;
        opt.selected = o.value === (this.value ?? "");
        select.appendChild(opt);
      }
      select.onchange = () => emit(select.value || undefined);
    }
  },
);
for (const tag of [
  "ha-selector-entity",
  "ha-selector-number",
  "ha-selector-select",
]) {
  customElements.define(tag, class extends HTMLElement {});
}

/** ha-area-picker: an "add" button opening a native select of areas. */
customElements.define(
  "ha-area-picker",
  class extends Stub {
    static props = ["hass", "value", "excludeAreas", "addButtonLabel"];
    render() {
      const label =
        this.addButtonLabel || this.getAttribute("add-button-label") || "Add";
      const exclude = this.excludeAreas || [];
      const areas = Object.values(this.hass?.areas || {}).filter(
        (a) => !exclude.includes(a.area_id),
      );
      this.shadowRoot.innerHTML = `<select style="${CONTROL_CSS}">
        <option value="">+ ${label}</option>
        ${areas
          .map((a) => `<option value="${a.area_id}">${a.name}</option>`)
          .join("")}</select>`;
      const select = this.shadowRoot.querySelector("select");
      select.onchange = () =>
        fire(this, "value-changed", { value: select.value || undefined });
    }
  },
);

/** ha-entity-picker (add-button): a native select of the entities. */
customElements.define(
  "ha-entity-picker",
  class extends Stub {
    static props = ["hass", "value", "includeEntities", "addButtonLabel"];
    render() {
      const label = this.addButtonLabel || "Add";
      const ids = this.includeEntities || [];
      const name = (id) =>
        this.hass?.states?.[id]?.attributes?.friendly_name || id;
      this.shadowRoot.innerHTML = `<select style="${CONTROL_CSS}">
        <option value="">+ ${label}</option>
        ${ids
          .map((id) => `<option value="${id}">${name(id)}</option>`)
          .join("")}</select>`;
      const select = this.shadowRoot.querySelector("select");
      select.onchange = () =>
        fire(this, "value-changed", { value: select.value || undefined });
    }
  },
);

/** Tabs: a bar of ha-tab-group-tab; a click fires wa-tab-show. */
customElements.define(
  "ha-tab-group",
  class extends Stub {
    connectedCallback() {
      super.connectedCallback();
      this.addEventListener("click", (e) => {
        const tab = e.target.closest?.("ha-tab-group-tab");
        if (tab && tab.parentElement === this) {
          fire(this, "wa-tab-show", { name: tab.getAttribute("panel") });
        }
      });
    }
    render() {
      this.shadowRoot.innerHTML = `<div style="display:flex;overflow-x:auto;
        border-bottom:1px solid var(--divider-color)">
        <slot name="nav"></slot><slot></slot></div>`;
    }
  },
);
customElements.define(
  "ha-tab-group-tab",
  class extends Stub {
    static props = ["active"];
    render() {
      const active = this.active;
      this.shadowRoot.innerHTML = `<div style="padding:12px 16px;
        cursor:pointer;font-size:14px;font-weight:500;white-space:nowrap;
        display:flex;align-items:center;
        color:${active ? "var(--primary-color)" : "var(--primary-text-color)"};
        border-bottom:2px solid ${
          active ? "var(--primary-color)" : "transparent"
        }"><slot></slot></div>`;
    }
  },
);

/**
 * HA's history-graph card (window.loadCardHelpers): one temperature curve
 * per entity around its current value, from made-up but stable data.
 */
customElements.define(
  "hui-history-graph-card",
  class extends Stub {
    static props = ["hass", "config"];
    render() {
      const { entities = [], hours_to_show: hours = 24 } = this.config || {};
      const colors = ["#4269d0", "#efb118", "#ff725c", "#6cc5b0"];
      const [width, height] = [860, 150];
      // The axis follows the values, in steps of 2 °C.
      const values = entities.map((id, i) => {
        const { attributes = {}, state } = this.hass?.states?.[id] ?? {};
        return Number(attributes.current_temperature ?? state) || 19.5 + i;
      });
      const low = 2 * Math.floor((Math.min(...values) - 1) / 2);
      const high = 2 * Math.ceil((Math.max(...values) + 1) / 2);
      const y = (t) => height - ((t - low) / (high - low)) * height;
      const ticks = [];
      for (let t = low; t <= high; t += 2) ticks.push(t);
      const series = entities.map((id, i) => {
        const { attributes = {}, state } = this.hass?.states?.[id] ?? {};
        const now = values[i];
        const points = Array.from({ length: 49 }, (_, k) => {
          const t = now + Math.sin((k - 48) / 5 + i * 0.6) * 0.9;
          return `${(k / 48) * width},${y(t).toFixed(1)}`;
        });
        return {
          color: colors[i % colors.length],
          name: attributes.friendly_name || id,
          points: points.join(" "),
        };
      });
      const grid = ticks
        .map(
          (t) => `<line x1="0" x2="${width}" y1="${y(t)}" y2="${y(t)}"
            stroke="var(--divider-color)" />
            <text x="-6" y="${y(t) + 4}" text-anchor="end">${t}°</text>`,
        )
        .join("");
      this.shadowRoot.innerHTML = `
        <div style="color:var(--secondary-text-color);font-size:12px">
          <svg viewBox="-32 -6 ${width + 32} ${height + 24}" width="100%"
            fill="currentColor">
            ${grid}
            ${series
              .map(
                (s) => `<polyline points="${s.points}" fill="none"
                  stroke="${s.color}" stroke-width="2" />`,
              )
              .join("")}
            <text x="0" y="${height + 16}">-${hours} h</text>
            <text x="${width}" y="${height + 16}" text-anchor="end">now</text>
          </svg>
          ${series
            .map(
              (s) => `<span style="margin-right:16px">
                <span style="color:${s.color}">●</span> ${s.name}</span>`,
            )
            .join("")}
        </div>`;
    }
  },
);
window.loadCardHelpers = async () => ({
  createCardElement: (config) => {
    const card = document.createElement("hui-history-graph-card");
    card.config = config;
    return card;
  },
});
