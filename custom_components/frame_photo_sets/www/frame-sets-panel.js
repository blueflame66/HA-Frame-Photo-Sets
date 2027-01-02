// Frame Sets sidebar panel for the Frame Photo Sets integration.
//
// Shows the artwork currently on the Frame with its matte (type and
// colour) and photo filter, with a pull-down for each underneath.
// All data and changes go through the integration's websocket commands
// (frame_photo_sets/sidebar_state, set_matte, set_photo_filter), which
// in turn use SamsungTV Smart's art services and matte select entities.

const MATTE_LABELS = {
  none: "None",
  modernthin: "Modern Thin",
  modern: "Modern",
  modernwide: "Modern Wide",
  flexible: "Flexible",
  shadowbox: "Shadowbox",
  panoramic: "Panoramic",
  triptych: "Triptych",
  mix: "Mix",
  squares: "Squares",
};

// Matte border widths for the preview, as [top/bottom, sides] in
// percent of the stage width (so equal numbers are equal on screen).
// Approximate: the TV's exact geometry varies by matte and artwork.
const MATTE_PADDING = {
  none: [0, 0],
  modernthin: [2, 2],
  modern: [5, 5],
  modernwide: [9, 9],
  flexible: [6, 6],
  shadowbox: [7, 7],
  panoramic: [13, 4],
  triptych: [5, 5],
  mix: [5, 5],
  squares: [5, 5],
};

// CSS approximations of the TV's photo filters for the preview only;
// the filter itself is applied by the TV.
const FILTER_CSS = {
  none: "none",
  original: "none",
  aqua: "saturate(1.25) hue-rotate(18deg) brightness(1.05)",
  artdeco: "contrast(1.28) saturate(1.45)",
  ink: "grayscale(1) contrast(1.32)",
  wash: "brightness(1.13) saturate(0.55) contrast(0.9)",
  pastel: "brightness(1.1) saturate(0.72) contrast(0.92)",
  feuve: "saturate(1.9) contrast(1.15) hue-rotate(-10deg)",
  fauve: "saturate(1.9) contrast(1.15) hue-rotate(-10deg)",
  mono: "grayscale(1) contrast(1.15)",
  noir: "grayscale(1) contrast(1.45) brightness(0.95)",
  watercolor: "saturate(1.1) brightness(1.08) contrast(0.9)",
  oil: "saturate(1.35) contrast(1.1)",
  posterize: "contrast(1.6) saturate(1.5)",
  quartertone: "sepia(0.5) contrast(1.1)",
};

function pretty(value) {
  if (!value) return "";
  if (MATTE_LABELS[value]) return MATTE_LABELS[value];
  return String(value)
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

class FrameSetsPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._state = null;
    this._busy = false;
    this._poll = null;
    this._shownContentId = null;
    this._shownImageUrl = null;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._load(true);
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    this._render();
    this._poll = setInterval(() => this._pollState(), 15000);
    if (this._hass && !this._state) this._load(true);
  }

  disconnectedCallback() {
    if (this._poll) clearInterval(this._poll);
    this._poll = null;
  }

  async _call(type, data = {}) {
    return this._hass.callWS({ type: `frame_photo_sets/${type}`, ...data });
  }

  async _load(refresh) {
    if (!this._hass || this._busy) return;
    this._busy = true;
    this._updateChrome();
    try {
      const state = await this._call("sidebar_state", { refresh });
      this._state = state;
      this._error = state.error || null;
    } catch (err) {
      this._error = err.message || String(err);
    } finally {
      this._busy = false;
      this._update();
    }
  }

  async _pollState() {
    if (!this._hass || this._busy || document.hidden) return;
    const active = this.shadowRoot.activeElement;
    if (active && active.tagName === "SELECT") return;
    try {
      const state = await this._call("sidebar_state", { refresh: false });
      const changed =
        state.current.content_id !== this._state?.current?.content_id ||
        state.art_mode !== this._state?.art_mode;
      this._state = state;
      this._error = state.error || null;
      this._update();
      // The slideshow moved on: read the new artwork from the TV itself.
      if (changed && state.current.content_id) this._load(true);
    } catch (err) {
      this._error = err.message || String(err);
      this._update();
    }
  }

  async _applyMatte() {
    const current = this._state?.current;
    if (!current?.content_id || this._busy) return;
    const matteType = this.shadowRoot.getElementById("matte-type").value;
    const matteColour = this.shadowRoot.getElementById("matte-colour").value;
    this._busy = true;
    this._error = null;
    this._previewMatte(matteType, matteColour);
    this._updateChrome();
    try {
      this._state = await this._call("set_matte", {
        content_id: current.content_id,
        matte_type: matteType,
        matte_colour: matteColour,
      });
      this._error = this._state.error || null;
    } catch (err) {
      this._error = err.message || String(err);
      this._busy = false;
      await this._load(true);
      return;
    }
    this._busy = false;
    this._update();
  }

  async _applyFilter() {
    const current = this._state?.current;
    const filterId = this.shadowRoot.getElementById("photo-filter").value;
    if (!current?.content_id || !filterId || this._busy) return;
    this._busy = true;
    this._error = null;
    this._previewFilter(filterId);
    this._updateChrome();
    try {
      this._state = await this._call("set_photo_filter", {
        content_id: current.content_id,
        filter_id: filterId,
      });
      this._error = this._state.error || null;
    } catch (err) {
      this._error = err.message || String(err);
      this._busy = false;
      await this._load(true);
      return;
    }
    this._busy = false;
    this._update();
  }

  _colourRgb(colourId) {
    const colour = (this._state?.matte_colours || []).find(
      (c) => c.id === colourId
    );
    return colour?.rgb ? `rgb(${colour.rgb.join(",")})` : "#e8e6e7";
  }

  _previewMatte(matteType, matteColour) {
    const matte = this.shadowRoot.getElementById("matte");
    const [top, side] = MATTE_PADDING[matteType] || [5, 5];
    matte.style.padding = `${top}% ${side}%`;
    matte.style.background =
      matteType === "none" ? "#111" : this._colourRgb(matteColour);
    this.shadowRoot.getElementById("matte-inner").classList.toggle(
      "shadowbox",
      matteType === "shadowbox"
    );
    this.shadowRoot.getElementById("colour-swatch").style.background =
      this._colourRgb(matteColour);
  }

  _previewFilter(filterId) {
    const img = this.shadowRoot.getElementById("artwork");
    img.style.filter =
      FILTER_CSS[String(filterId || "none").toLowerCase()] || "none";
  }

  _render() {
    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          height: 100%;
          overflow-y: auto;
          background: var(--primary-background-color);
          color: var(--primary-text-color);
          font-family: var(--paper-font-body1_-_font-family, inherit);
        }
        .wrap { max-width: 980px; margin: 0 auto; padding: 24px 20px 40px; }
        header {
          display: flex; align-items: center; justify-content: space-between;
          gap: 16px; margin-bottom: 4px;
        }
        h1 { font-size: 28px; font-weight: 500; margin: 0; }
        .status { color: var(--secondary-text-color); margin: 0 0 18px; }
        button {
          background: var(--card-background-color);
          color: var(--primary-text-color);
          border: 1px solid var(--divider-color);
          border-radius: 8px; padding: 8px 14px; cursor: pointer;
          font: inherit;
        }
        button:disabled { opacity: 0.55; cursor: default; }
        .stage {
          aspect-ratio: 16 / 9;
          background: #111;
          border-radius: 6px;
          overflow: hidden;
          box-shadow: 0 6px 24px rgba(0,0,0,0.35);
        }
        #matte {
          box-sizing: border-box;
          width: 100%; height: 100%;
          transition: padding 0.35s ease, background 0.35s ease;
        }
        #matte-inner {
          width: 100%; height: 100%;
          overflow: hidden;
          background: #222;
          display: flex; align-items: center; justify-content: center;
        }
        #matte-inner.shadowbox {
          box-shadow: inset 0 0 0 1px rgba(0,0,0,0.35),
            inset 6px 6px 18px rgba(0,0,0,0.45);
        }
        #artwork {
          width: 100%; height: 100%;
          object-fit: cover;
          display: block;
          transition: filter 0.35s ease;
        }
        .placeholder {
          color: #bbb; text-align: center; padding: 24px;
        }
        .caption {
          display: flex; flex-wrap: wrap; gap: 6px 18px;
          margin: 12px 2px 20px;
          color: var(--secondary-text-color);
        }
        .caption strong { color: var(--primary-text-color); font-weight: 500; }
        .controls {
          background: var(--card-background-color);
          border: 1px solid var(--divider-color);
          border-radius: 12px;
          padding: 18px;
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          gap: 16px;
        }
        @media (max-width: 700px) {
          .controls { grid-template-columns: 1fr; }
        }
        .control label {
          display: block; margin-bottom: 8px;
          color: var(--secondary-text-color); font-size: 14px;
        }
        .select-row { display: flex; align-items: center; gap: 10px; }
        select {
          flex: 1; min-width: 0;
          background: var(--primary-background-color);
          color: var(--primary-text-color);
          border: 1px solid var(--divider-color);
          border-radius: 8px;
          padding: 10px;
          font: inherit;
        }
        select:disabled { opacity: 0.55; }
        #colour-swatch {
          width: 22px; height: 22px; flex: none;
          border-radius: 50%;
          border: 1px solid var(--divider-color);
        }
        .note { color: var(--secondary-text-color); margin-top: 16px; }
        .error {
          color: var(--error-color, #db4437);
          margin-top: 16px; white-space: pre-wrap;
        }
      </style>
      <div class="wrap">
        <header>
          <h1>Frame Sets</h1>
          <button id="refresh" type="button">Refresh</button>
        </header>
        <p class="status" id="status">Loading current artwork…</p>
        <div class="stage">
          <div id="matte">
            <div id="matte-inner">
              <img id="artwork" alt="Artwork currently on the Frame" hidden>
              <div class="placeholder" id="placeholder">
                No artwork reported by the Frame yet.
              </div>
            </div>
          </div>
        </div>
        <div class="caption" id="caption"></div>
        <div class="controls">
          <div class="control">
            <label for="matte-type">Matte type</label>
            <div class="select-row">
              <select id="matte-type"></select>
            </div>
          </div>
          <div class="control">
            <label for="matte-colour">Matte colour</label>
            <div class="select-row">
              <span id="colour-swatch"></span>
              <select id="matte-colour"></select>
            </div>
          </div>
          <div class="control">
            <label for="photo-filter">Photo filter</label>
            <div class="select-row">
              <select id="photo-filter"></select>
            </div>
          </div>
        </div>
        <p class="note" id="note"></p>
        <p class="error" id="error" hidden></p>
      </div>`;
    this.shadowRoot
      .getElementById("refresh")
      .addEventListener("click", () => this._load(true));
    this.shadowRoot
      .getElementById("matte-type")
      .addEventListener("change", () => this._applyMatte());
    this.shadowRoot
      .getElementById("matte-colour")
      .addEventListener("change", () => this._applyMatte());
    this.shadowRoot
      .getElementById("photo-filter")
      .addEventListener("change", () => this._applyFilter());
  }

  _fillSelect(id, options, current, placeholder) {
    const select = this.shadowRoot.getElementById(id);
    const values = options.map((o) => o.value).join("\n");
    if (select.dataset.values !== values) {
      select.dataset.values = values;
      select.innerHTML = "";
      if (placeholder) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = placeholder;
        select.appendChild(opt);
      }
      for (const option of options) {
        const opt = document.createElement("option");
        opt.value = option.value;
        opt.textContent = option.label;
        select.appendChild(opt);
      }
    }
    select.value = current ?? "";
    if (select.value !== (current ?? "")) select.value = "";
  }

  _updateChrome() {
    const root = this.shadowRoot;
    if (!root.getElementById("refresh")) return;
    root.getElementById("refresh").disabled = this._busy;
    for (const id of ["matte-type", "matte-colour", "photo-filter"]) {
      root.getElementById(id).disabled =
        this._busy || !this._state?.current?.content_id;
    }
    const type = root.getElementById("matte-type").value;
    if (type === "none") root.getElementById("matte-colour").disabled = true;
  }

  _update() {
    const root = this.shadowRoot;
    if (!root.getElementById("status")) return;
    const state = this._state;
    const current = state?.current || {};

    const statusBits = [];
    if (state?.loaded_set) statusBits.push(`Loaded set: ${state.loaded_set}`);
    statusBits.push(
      state?.art_mode === "on"
        ? "Art Mode on"
        : state?.art_mode === "off"
          ? "Art Mode off"
          : "Art Mode status unknown"
    );
    if (this._busy) statusBits.push("Working…");
    root.getElementById("status").textContent = statusBits.join(" · ");

    const img = root.getElementById("artwork");
    const placeholder = root.getElementById("placeholder");
    if (current.image_url && current.content_id) {
      let url = current.image_url;
      if (this._shownContentId !== current.content_id) {
        url += (url.includes("?") ? "&" : "?") +
          `fps=${encodeURIComponent(current.content_id)}`;
        this._shownContentId = current.content_id;
        this._shownImageUrl = url;
      } else {
        url = this._shownImageUrl || url;
      }
      if (img.getAttribute("src") !== url) img.setAttribute("src", url);
      img.hidden = false;
      placeholder.hidden = true;
    } else {
      img.hidden = true;
      placeholder.hidden = false;
      placeholder.textContent = current.content_id
        ? "No preview image available for the current artwork."
        : "No artwork reported by the Frame yet. Is Art Mode on?";
    }

    if (current.matte_type) {
      this._previewMatte(current.matte_type, current.matte_colour);
    }
    this._previewFilter(current.photo_filter || "none");

    const captionEl = root.getElementById("caption");
    captionEl.innerHTML = "";
    const addCaption = (label, value) => {
      const span = document.createElement("span");
      if (label) span.append(`${label}: `);
      const strong = document.createElement("strong");
      strong.textContent = value;
      span.appendChild(strong);
      captionEl.appendChild(span);
    };
    if (current.filename) {
      addCaption(
        null,
        current.filename + (current.set ? ` · ${current.set}` : "")
      );
    } else if (current.content_id) {
      addCaption(null, current.content_id);
    }
    if (current.matte_type) {
      addCaption(
        "Matte",
        pretty(current.matte_type) +
          (current.matte_type !== "none"
            ? ` · ${pretty(current.matte_colour)}`
            : "")
      );
    }
    addCaption(
      "Filter",
      current.photo_filter
        ? pretty(current.photo_filter)
        : "not reported by the TV"
    );

    this._fillSelect(
      "matte-type",
      (state?.matte_types || []).map((t) => ({ value: t, label: pretty(t) })),
      current.matte_type
    );
    this._fillSelect(
      "matte-colour",
      (state?.matte_colours || []).map((c) => ({
        value: c.id,
        label: pretty(c.id),
      })),
      current.matte_colour
    );
    const filters = state?.photo_filters || [];
    this._fillSelect(
      "photo-filter",
      filters.map((f) => ({ value: f, label: pretty(f) })),
      current.photo_filter,
      current.photo_filter
        ? null
        : filters.length
          ? "Not reported by the TV"
          : "Unavailable"
    );

    const notes = [
      "Matte and filter changes apply to the TV straight away. " +
        "Use Save mattes to folder to keep a matte change in the set; " +
        "the preview matte and filter are approximations.",
    ];
    if (!current.photo_filter) {
      notes.push(
        "The TV does not report the current photo filter, so the " +
          "dropdown shows it once you set one here (and remembers it " +
          "per artwork)."
      );
    }
    root.getElementById("note").textContent = notes.join(" ");

    const error = root.getElementById("error");
    error.hidden = !this._error;
    error.textContent = this._error || "";
    this._updateChrome();
  }
}

if (!customElements.get("frame-sets-panel")) {
  customElements.define("frame-sets-panel", FrameSetsPanel);
}
