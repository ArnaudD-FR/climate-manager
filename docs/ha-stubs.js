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
 * A day with a night setback (17 °C from 22:30 to 06:30), for harnesses
 * without a hass.history. A valve heats below its setpoint and, now and then,
 * to hold it; a room sensor reads a little under the valve.
 */
const dayHistory = (now, valve) => {
  const end = Date.now();
  const target = Array.from({ length: 145 }, (_, k) => {
    const time = new Date(end - (144 - k) * 600000);
    const hour = time.getHours() + time.getMinutes() / 60;
    return hour >= 6.5 && hour < 22.5 ? 20 : 17;
  });
  let temp = 20;
  const current = target.map((setpoint) => {
    temp +=
      setpoint > temp
        ? Math.min(setpoint - temp, 0.3)
        : (setpoint - temp) * 0.02;
    return temp;
  });
  // The last rise ends on the value the card shows.
  const rise = current.length - 1 - target.lastIndexOf(17);
  const from = current[current.length - 1 - rise];
  for (let i = 1; i <= rise; i++) {
    current[current.length - 1 - rise + i] = from + ((now - from) * i) / rise;
  }
  const heating = current.map((t, k) =>
    t < target[k] - 0.1 && (k === 0 || t >= current[k - 1])
      ? true
      : Math.abs(t - target[k]) < 0.1 && Math.sin(k * 0.5) > 0.4,
  );
  const offset = valve ? 0 : -0.2;
  return {
    // A valve holding its setpoint makes the reading waver.
    current: current.map((t, k) => {
      const holding =
        k < current.length - rise && Math.abs(t - target[k]) < 0.1;
      const waver = holding ? Math.sin(k * 1.9) / (valve ? 8 : 14) : 0;
      return t + waver + offset * Math.min(1, (current.length - 1 - k) / rise);
    }),
    target,
    heating,
  };
};

/**
 * Time axis of a graph of the last `hours`: a line every eighth of the span,
 * on the hour, labelled HH:MM (the weekday at midnight), as HA does; over
 * several days, one line per midnight. The screenshot script pins the clock,
 * so "now" is the captured moment.
 */
const timeAxis = (hours, width, height) => {
  const end = Math.floor(Date.now() / 60000) * 60000;
  const start = end - hours * 3600000;
  const step = hours > 24 ? 24 : Math.max(1, Math.round(hours / 8));
  const tick = new Date(start);
  tick.setMinutes(0, 0, 0);
  const marks = [];
  for (; tick.getTime() <= end; tick.setHours(tick.getHours() + 1)) {
    if (tick.getTime() < start || tick.getHours() % step) continue;
    const x = ((tick.getTime() - start) / (end - start)) * width;
    const label = tick.getHours()
      ? `${String(tick.getHours()).padStart(2, "0")}:00`
      : tick.toLocaleDateString("en-GB", { weekday: "short" });
    // A label centred too close to an edge would be cut off.
    const anchor = x > width - 20 ? "end" : x < 20 ? "start" : "middle";
    marks.push(`<line x1="${x}" x2="${x}" y1="0" y2="${height}"
        stroke="var(--divider-color)" />
      <text x="${x}" y="${
        height + 16
      }" text-anchor="${anchor}">${label}</text>`);
  }
  return marks.join("");
};

/**
 * The last `hours` of a history holding one day, a point every 10 min: cut
 * for a shorter period, the same day repeated for a longer one.
 */
const lastHours = (values, hours) => {
  const day = values.length - 1;
  const length = hours * 6 + 1;
  return Array.from({ length }, (_, k) => {
    const back = length - 1 - k;
    return values[back && back % day === 0 ? 0 : day - (back % day)];
  });
};

/**
 * Documentation callouts over a graph, not part of HA: an oval round a time
 * span {from, to}, a dashed line {at} and their label.
 */
const callouts = (list, hours, width, height) => {
  const end = Math.floor(Date.now() / 60000) * 60000;
  const start = end - hours * 3600000;
  const x = (iso) => ((Date.parse(iso) - start) / (end - start)) * width;
  const color = "var(--primary-text-color)";
  const drawn = list.map((mark, i) => {
    const [from, to, at] = [x(mark.from), x(mark.to), x(mark.at)];
    // An oval round the boosted setpoint and the rise of the temperature.
    const cx = (from + to) / 2;
    const [rx, ry] = [(to - from) / 2 + 12, height * 0.24];
    const cy = ry - 2;
    // The labels are stacked low in the graph, under their oval: on its
    // left, or on its right when there is no room there.
    const row = height - 70 + i * 30;
    const boxWidth = mark.label.length * 7 + 16;
    const onRight = cx - 30 - boxWidth < 0;
    const left = onRight ? cx + 30 : cx - 30 - boxWidth;
    const edge = onRight ? left : left + boxWidth;
    return {
      shape: `
        <ellipse cx="${cx}" cy="${cy}" rx="${rx}" ry="${ry}"
          fill="#ff5722" fill-opacity="0.12" stroke="#ff5722"
          stroke-width="3" />
        <line x1="${at}" x2="${at}" y1="0" y2="${height}"
          stroke="${color}" stroke-width="2" stroke-dasharray="5 4" />`,
      label: `
        <polyline points="${edge},${row} ${cx},${row} ${cx},${cy + ry}"
          fill="none" stroke="#ff5722" stroke-width="1.5" />
        <circle cx="${cx}" cy="${cy + ry}" r="3.5" fill="#ff5722" />
        <rect x="${left}" y="${row - 12}" width="${boxWidth}"
          height="24" rx="4" fill="var(--card-background-color)"
          stroke="#ff5722" />
        <text x="${left + boxWidth / 2}" y="${row + 5}" font-size="13"
          font-weight="600" text-anchor="middle">${mark.label}</text>`,
    };
  });
  // Every label over every span.
  return [...drawn.map((d) => d.shape), ...drawn.map((d) => d.label)].join("");
};

/**
 * HA's history-graph card (window.loadCardHelpers): per entity, the current
 * temperature and, for a climate entity, its target in steps over a filled
 * area. From hass.history (use cases: generated from the coordinator's
 * setpoints), else a made-up but stable day.
 */
customElements.define(
  "hui-history-graph-card",
  class extends Stub {
    static props = ["hass", "config"];
    render() {
      const { entities = [], hours_to_show: hours = 24 } = this.config || {};
      const colors = ["#4269d0", "#efb118", "#ff725c", "#6cc5b0"];
      const [width, height] = [860, 220];
      const series = [];
      const areas = [];
      entities.forEach((id) => {
        const { attributes = {}, state } = this.hass?.states?.[id] ?? {};
        const now = Number(attributes.current_temperature ?? state) || 20;
        const name = attributes.friendly_name || id;
        const valve = id.startsWith("climate.");
        const made = this.hass?.history?.[id] ?? dayHistory(now, valve);
        // One colour per series, in order, as HA does.
        const color = () => colors[series.length % colors.length];
        series.push({
          color: color(),
          name: `${name} current temperature`,
          values: lastHours(made.current, hours),
        });
        if (made.target && valve) {
          series.push({
            color: color(),
            name: `${name} target temperature`,
            values: lastHours(made.target, hours),
            step: true,
          });
          // As HA does: a shaded area under the temperature while the valve
          // heats, with no legend entry.
          const heating = lastHours(made.heating ?? [], hours);
          const measured = lastHours(made.current, hours);
          areas.push({ measured, heating });
        }
      });
      // The axis follows the values, in steps of 2 °C.
      const all = series.flatMap((s) => s.values);
      const low = 2 * Math.floor((Math.min(...all) - 1) / 2);
      const high = 2 * Math.ceil((Math.max(...all) + 0.5) / 2);
      const y = (t) => height - ((t - low) / (high - low)) * height;
      const points = ({ values, step }) =>
        values
          .flatMap((t, k) => {
            const x = (k / (values.length - 1)) * width;
            const before = step && k ? values[k - 1] : t;
            return [`${x},${y(before)}`, `${x},${y(t)}`];
          })
          .join(" ");
      const ticks = [];
      for (let t = low; t <= high; t += 2) ticks.push(t);
      const grid = ticks
        .map(
          (t) => `<line x1="0" x2="${width}" y1="${y(t)}" y2="${y(t)}"
            stroke="var(--divider-color)" />
            <text x="-6" y="${y(t) + 4}" text-anchor="end">${t}°</text>`,
        )
        .join("");
      // One shape per heating run, its top along the temperature line.
      const heated = areas
        .map(({ measured, heating }) => {
          const step = width / (measured.length - 1);
          const runs = [];
          for (let k = 0; k < measured.length - 1; k++) {
            if (!heating[k]) continue;
            if (!heating[k - 1]) runs.push([k, k + 1]);
            else runs[runs.length - 1][1] = k + 1;
          }
          return runs
            .map(([from, to]) => {
              const top = measured
                .slice(from, to + 1)
                .map((t, k) => `${(from + k) * step},${y(t)}`)
                .join(" ");
              return `<polygon points="${from * step},${height} ${top}
                ${to * step},${height}" />`;
            })
            .join("");
        })
        .join("");
      // Targets under the readings.
      const lines = [...series]
        .sort((a, b) => Number(!a.step) - Number(!b.step))
        .map((s) => {
          return `<polyline points="${points(s)}" fill="none"
            stroke="${s.color}" stroke-width="1.5" />`;
        })
        .join("");
      this.shadowRoot.innerHTML = `
        <div style="color:var(--secondary-text-color);font-size:12px">
          <svg viewBox="-32 -6 ${width + 32} ${height + 24}" width="100%"
            fill="currentColor">
            ${grid}
            ${timeAxis(hours, width, height)}
            <g fill="var(--state-climate-heat-color, #ff8100)"
              opacity="0.45">${heated}</g>
            ${lines}
            ${callouts(this.hass?.historyMarks ?? [], hours, width, height)}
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
