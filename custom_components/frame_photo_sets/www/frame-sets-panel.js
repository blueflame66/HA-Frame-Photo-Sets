// Frame Sets sidebar panel for the Frame Photo Sets integration.
//
// Shows the artwork currently on the Frame with its matte (type and
// colour), the photoset in use highlighted below it, an editable file
// name, matte pull-downs, and a Rotation (slideshow) section.  Matte
// and file-name changes update the photoset's frame.json immediately.
// All data and changes go through the integration's websocket commands,
// which in turn use SamsungTV Smart's art services and matte selects.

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

const ROTATION_LABELS = {
  "3min": "Every 3 minutes",
  "15min": "Every 15 minutes",
  "1h": "Every hour",
  "12h": "Every 12 hours",
  "1d": "Every day",
  "7d": "Every 7 days",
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
    this._filenameDirty = false;
    this._rotationTouched = false;
    this._lastRotationKey = null;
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
    if (active && (active.tagName === "SELECT" || active.tagName === "INPUT")) return;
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

  async _rename() {
    const current = this._state?.current;
    const filename = this.shadowRoot.getElementById("filename").value.trim();
    if (!current?.content_id || !filename || this._busy) return;
    if (filename === current.filename) return;
    this._busy = true;
    this._error = null;
    this._updateChrome();
    try {
      this._state = await this._call("rename_photo", {
        content_id: current.content_id,
        filename,
      });
      this._error = this._state.error || null;
      this._filenameDirty = false;
    } catch (err) {
      this._error = err.message || String(err);
      this._busy = false;
      await this._load(true);
      return;
    }
    this._busy = false;
    this._update();
  }

  async _applyRotation() {
    if (this._busy) return;
    const duration = this.shadowRoot.getElementById("rotation-frequency").value;
    const shuffle =
      this.shadowRoot.getElementById("rotation-order").value === "shuffle";
    this._busy = true;
    this._error = null;
    this._updateChrome();
    try {
      this._state = await this._call("set_rotation", { duration, shuffle });
      this._error = this._state.error || null;
      this._rotationTouched = false;
    } catch (err) {
      this._error = err.message || String(err);
      this._busy = false;
      await this._load(true);
      return;
    }
    this._busy = false;
    this._update();
  }

  async _stopRotation() {
    if (this._busy) return;
    this._busy = true;
    this._error = null;
    this._updateChrome();
    try {
      this._state = await this._call("stop_rotation");
      this._error = this._state.error || null;
      this._rotationTouched = false;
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
        }
        .placeholder {
          color: #bbb; text-align: center; padding: 24px;
        }
        .caption {
          display: flex; flex-wrap: wrap; gap: 6px 18px;
          color: var(--secondary-text-color);
        }
        .caption strong { color: var(--primary-text-color); font-weight: 500; }
        .controls {
          background: var(--card-background-color);
          border: 1px solid var(--divider-color);
          border-radius: 12px;
          padding: 18px;
          display: grid;
          grid-template-columns: repeat(2, 1fr);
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
        .info { margin: 14px 2px 20px; }
        .photoset {
          display: inline-block;
          background: var(--primary-color);
          color: var(--text-primary-color, #fff);
          border-radius: 999px;
          padding: 6px 16px;
          font-size: 17px;
          font-weight: 600;
          margin-bottom: 10px;
        }
        .photoset .label { font-weight: 400; opacity: 0.85; }
        .filename-row {
          display: flex; align-items: center; gap: 10px; margin-top: 14px;
        }
        .filename-row label {
          color: var(--secondary-text-color); font-size: 14px; flex: none;
        }
        .filename-row input {
          flex: 1; min-width: 0;
          background: var(--card-background-color);
          color: var(--primary-text-color);
          border: 1px solid var(--divider-color);
          border-radius: 8px;
          padding: 10px;
          font: inherit;
        }
        .filename-row input:disabled { opacity: 0.55; }
        .rotation {
          background: var(--card-background-color);
          border: 1px solid var(--divider-color);
          border-radius: 12px;
          padding: 18px;
          margin-top: 16px;
        }
        .rotation h2 { font-size: 20px; font-weight: 500; margin: 0 0 6px; }
        .rotation-status { color: var(--secondary-text-color); margin: 0 0 16px; }
        .rotation-status strong { color: var(--primary-text-color); }
        .rotation-controls {
          display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px;
        }
        @media (max-width: 700px) {
          .rotation-controls { grid-template-columns: 1fr; }
        }
        .rotation-buttons {
          display: flex; gap: 10px; margin-top: 16px; flex-wrap: wrap;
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
        <div class="info">
          <div class="photoset" id="photoset" hidden></div>
          <div class="caption" id="caption"></div>
          <div class="filename-row">
            <label for="filename">File name</label>
            <input id="filename" type="text" spellcheck="false">
            <button id="rename" type="button">Rename file</button>
          </div>
        </div>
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
        </div>
        <div class="rotation">
          <h2>Rotation</h2>
          <p class="rotation-status" id="rotation-status"></p>
          <div class="rotation-controls">
            <div class="control">
              <label for="rotation-frequency">Rotation frequency</label>
              <div class="select-row">
                <select id="rotation-frequency"></select>
              </div>
            </div>
            <div class="control">
              <label for="rotation-order">Order</label>
              <div class="select-row">
                <select id="rotation-order">
                  <option value="shuffle">Shuffle</option>
                  <option value="in-order">In order</option>
                </select>
              </div>
            </div>
          </div>
          <div class="rotation-buttons">
            <button id="rotation-apply" type="button">Apply rotation</button>
            <button id="rotation-stop" type="button">Stop rotation</button>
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
    const filenameInput = this.shadowRoot.getElementById("filename");
    filenameInput.addEventListener("input", () => {
      this._filenameDirty = true;
      this._updateChrome();
    });
    filenameInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") this._rename();
    });
    this.shadowRoot
      .getElementById("rename")
      .addEventListener("click", () => this._rename());
    for (const id of ["rotation-frequency", "rotation-order"]) {
      this.shadowRoot.getElementById(id).addEventListener("change", () => {
        this._rotationTouched = true;
      });
    }
    this.shadowRoot
      .getElementById("rotation-apply")
      .addEventListener("click", () => this._applyRotation());
    this.shadowRoot
      .getElementById("rotation-stop")
      .addEventListener("click", () => this._stopRotation());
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
    const current = this._state?.current;
    root.getElementById("refresh").disabled = this._busy;
    for (const id of ["matte-type", "matte-colour"]) {
      root.getElementById(id).disabled =
        this._busy || !current?.content_id;
    }
    const type = root.getElementById("matte-type").value;
    if (type === "none") root.getElementById("matte-colour").disabled = true;

    const filenameInput = root.getElementById("filename");
    filenameInput.disabled = this._busy || !current?.filename;
    root.getElementById("rename").disabled =
      this._busy ||
      !current?.filename ||
      filenameInput.value.trim() === current.filename ||
      !filenameInput.value.trim();

    const rotation = this._state?.rotation;
    root.getElementById("rotation-frequency").disabled = this._busy;
    root.getElementById("rotation-order").disabled = this._busy;
    root.getElementById("rotation-apply").disabled = this._busy;
    root.getElementById("rotation-stop").disabled =
      this._busy || !rotation?.active;
  }

  _update() {
    const root = this.shadowRoot;
    if (!root.getElementById("status")) return;
    const state = this._state;
    const current = state?.current || {};

    const statusBits = [
      state?.art_mode === "on"
        ? "Art Mode on"
        : state?.art_mode === "off"
          ? "Art Mode off"
          : "Art Mode status unknown",
    ];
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
        this._filenameDirty = false;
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

    // Information below the artwork, photoset in use highlighted.
    const photosetEl = root.getElementById("photoset");
    const photoset = current.set || state?.loaded_set;
    photosetEl.hidden = !photoset;
    photosetEl.innerHTML = "";
    if (photoset) {
      const label = document.createElement("span");
      label.className = "label";
      label.textContent = "Photoset: ";
      photosetEl.appendChild(label);
      photosetEl.append(photoset);
    }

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
      addCaption(null, current.filename);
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

    const filenameInput = root.getElementById("filename");
    if (!this._filenameDirty) {
      filenameInput.value = current.filename || "";
    }
    filenameInput.placeholder = current.filename
      ? ""
      : "Current artwork is not in a photoset";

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

    // Rotation section.
    const rotation = state?.rotation || {};
    const rotationStatus = root.getElementById("rotation-status");
    rotationStatus.innerHTML = "";
    const rotationStrong = document.createElement("strong");
    if (rotation.active) {
      rotationStrong.textContent = "Rotation is active";
      rotationStatus.appendChild(rotationStrong);
      rotationStatus.append(
        ` — ${(ROTATION_LABELS[rotation.duration] ||
          `Every ${rotation.duration_minutes} minutes`).toLowerCase()}, ` +
          (rotation.shuffle ? "shuffle" : "in order") +
          (rotation.category_id === "MY-C0002"
            ? ", My Photos"
            : rotation.category_id
              ? `, ${rotation.category_id}`
              : "")
      );
    } else {
      rotationStrong.textContent = "Rotation is not active";
      rotationStatus.appendChild(rotationStrong);
    }

    const frequencyOptions = (rotation.options || []).map((option) => ({
      value: option,
      label: ROTATION_LABELS[option] || option,
    }));
    if (
      rotation.active &&
      rotation.duration &&
      !frequencyOptions.some((o) => o.value === rotation.duration)
    ) {
      frequencyOptions.push({
        value: rotation.duration,
        label: `Every ${rotation.duration_minutes} minutes`,
      });
    }
    const rotationKey = [
      rotation.active,
      rotation.duration,
      rotation.shuffle,
    ].join("|");
    if (rotationKey !== this._lastRotationKey) {
      this._lastRotationKey = rotationKey;
      this._rotationTouched = false;
    }
    if (!this._rotationTouched) {
      this._fillSelect(
        "rotation-frequency",
        frequencyOptions,
        rotation.active ? rotation.duration : rotation.default_duration
      );
      root.getElementById("rotation-order").value = (
        rotation.active ? rotation.shuffle : rotation.default_shuffle
      )
        ? "shuffle"
        : "in-order";
    } else {
      // Keep the user's picks, but make sure the options exist.
      const frequency = root.getElementById("rotation-frequency");
      const picked = frequency.value;
      this._fillSelect("rotation-frequency", frequencyOptions, picked);
    }

    root.getElementById("note").textContent =
      "Matte, matte colour and file-name changes update the photoset's " +
      "frame.json immediately. The preview matte is an approximation " +
      "of what the TV shows.";

    const error = root.getElementById("error");
    error.hidden = !this._error;
    error.textContent = this._error || "";
    this._updateChrome();
  }
}

if (!customElements.get("frame-sets-panel")) {
  customElements.define("frame-sets-panel", FrameSetsPanel);
}
