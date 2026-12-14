/**
 * Card 06 — Settings (faithful to 06/Settings.png + collapsible Pilot Study Protocol controls).
 */

import { ICONS, escapeHtml } from "./i18n.js";

let protocolAccordionOpen = false;

export function renderSettingsCard(container, ctx) {
  const { settings, presets, callbacks } = ctx;
  const lang = settings.language || "bilingual";
  const prevDetails = container.querySelector("#st-protocol-details");
  if (prevDetails) {
    protocolAccordionOpen = prevDetails.open;
  }

  const shortPresetLabels = {
    pilot_3_window: lang === "zh" ? "预实验三窗口" : "Pilot 3-Window",
    random_20m: lang === "zh" ? "随机 20 分钟" : "Random 20 min",
    random_20_30m: lang === "zh" ? "随机 20–30 分钟" : "Random 20–30 min",
    demo_fast: lang === "zh" ? "快速演示模式" : "Demo Fast",
  };
  const presetOptions = Object.values(presets || {})
    .map((p) => {
      const label = shortPresetLabels[p.id] || (lang === "zh" ? p.label_zh : p.label_en);
      return `<option value="${escapeHtml(p.id)}" ${p.id === settings.sampling_strategy ? "selected" : ""}>${escapeHtml(label)}</option>`;
    })
    .join("");

  container.innerHTML = `
    <div class="card-header">
      <div class="brand-lockup">
        <span class="attune-logo-mark">${ICONS.logo}</span>
        <span class="brand-title">Attune.</span>
      </div>
      <button class="dots-btn" id="st-btn-back" title="Back to Focus Widget" aria-label="Back to Focus">
        <span></span><span></span><span></span>
      </button>
    </div>

    <div class="settings-list">
      <div class="setting-row">
        <div class="setting-left">
          ${ICONS.camera}
          <div>
            <div class="setting-title">Eye Signals (EAR / PERCLOS)</div>
            <div class="setting-desc">${lang === "zh" ? "仅本地内存提取眼部指标，不存视频" : "Local-only derived features, zero raw video"}</div>
          </div>
        </div>
        <label class="toggle-switch">
          <input type="checkbox" id="st-eye-toggle" ${settings.eye_signals_enabled ? "checked" : ""} />
          <span class="toggle-slider"></span>
        </label>
      </div>

      <div class="setting-row">
        <div class="setting-left">
          ${ICONS.monitor}
          <div>
            <div class="setting-title">Work Context Events</div>
            <div class="setting-desc">${lang === "zh" ? "记录任务切换、停顿与输入节律（不读屏幕）" : "Task switches & cadence only (no screen/text capture)"}</div>
          </div>
        </div>
        <label class="toggle-switch">
          <input type="checkbox" id="st-context-toggle" ${settings.work_context_enabled ? "checked" : ""} />
          <span class="toggle-slider"></span>
        </label>
      </div>

      <div class="setting-row">
        <div class="setting-left">
          ${ICONS.timer}
          <div>
            <div class="setting-title">Sampling Strategy</div>
          </div>
        </div>
        <select class="strategy-select" id="st-strategy-select" aria-label="Sampling Strategy">
          ${presetOptions}
        </select>
      </div>
    </div>

    <details class="protocol-accordion" id="st-protocol-details" ${protocolAccordionOpen ? "open" : ""}>
      <summary>
        <span>${lang === "zh" ? "预实验协议与研究参数设置" : "Pilot Study Protocol &amp; Controls"}</span>
        <span>${ICONS.chevronDown}</span>
      </summary>
      <div class="protocol-body">
        <div class="mini-setting-row">
          <span>Participant ID</span>
          <input type="text" id="st-participant-id" value="${escapeHtml(settings.participant_id)}" style="width:92px;" />
        </div>
        <div class="mini-setting-row">
          <span>Chronotype</span>
          <select id="st-chronotype">
            <option value="morning" ${settings.chronotype === "morning" ? "selected" : ""}>Morning</option>
            <option value="intermediate" ${settings.chronotype === "intermediate" ? "selected" : ""}>Intermediate</option>
            <option value="evening" ${settings.chronotype === "evening" ? "selected" : ""}>Evening</option>
          </select>
        </div>
        <div class="mini-setting-row">
          <span>Camera Input</span>
          <select id="st-camera-source">
            <option value="browser" ${settings.camera_source === "browser" ? "selected" : ""}>Browser Webcam</option>
            <option value="simulator" ${settings.camera_source === "simulator" ? "selected" : ""}>Synthetic Simulator</option>
            <option value="native" ${settings.camera_source === "native" ? "selected" : ""}>Native OpenCV</option>
          </select>
        </div>
        <div class="mini-setting-row">
          <span>Q3 Occasional Rate</span>
          <select id="st-q3-prob">
            <option value="0" ${Number(settings.q3_probability) === 0 ? "selected" : ""}>0% (Off)</option>
            <option value="0.33" ${Math.abs(Number(settings.q3_probability) - 0.33) < 0.05 ? "selected" : ""}>33%</option>
            <option value="0.5" ${Math.abs(Number(settings.q3_probability) - 0.5) < 0.05 ? "selected" : ""}>50% (Default)</option>
            <option value="1" ${Number(settings.q3_probability) === 1 ? "selected" : ""}>100% (Every check-in)</option>
          </select>
        </div>
        <div class="mini-setting-row">
          <span>Start / End Q2 Anchors</span>
          <input type="checkbox" id="st-anchors" ${settings.start_end_anchors_enabled ? "checked" : ""} />
        </div>
        <div class="mini-setting-row">
          <span>Show VAS Number Badge</span>
          <input type="checkbox" id="st-vas-badge" ${settings.show_vas_numeric_badge !== false ? "checked" : ""} />
        </div>
        <div class="mini-setting-row">
          <span>Separate Sleepiness Item (Study)</span>
          <input type="checkbox" id="st-sleepiness" ${settings.sleepiness_item_enabled ? "checked" : ""} />
        </div>
        <div class="mini-setting-row">
          <span>Exploratory Answer-Window Cam</span>
          <input type="checkbox" id="st-ans-cam" ${settings.answer_camera_exploratory ? "checked" : ""} />
        </div>
        <div class="mini-setting-row">
          <span>Experimental Reverse Feedback</span>
          <input type="checkbox" id="st-rf" ${settings.reverse_feedback_enabled ? "checked" : ""} />
        </div>
        <div class="mini-setting-row">
          <span>Desktop Prompt Notification</span>
          <input type="checkbox" id="st-notify" ${settings.desktop_notifications_enabled !== false ? "checked" : ""} />
        </div>
        <div class="mini-setting-row">
          <span>Gentle Chime (Optional)</span>
          <input type="checkbox" id="st-chime" ${settings.gentle_chime_enabled ? "checked" : ""} />
        </div>
        <div class="mini-setting-row" style="padding-top:6px;border-top:1px solid var(--border-hairline);">
          <span>Local Eye Sensing Consent</span>
          <button type="button" class="mini-action-btn" id="st-btn-consent">
            ${ctx.state && ctx.state.eye_consent_granted ? "Revoke &amp; Purge" : "Grant Consent"}
          </button>
        </div>
      </div>
    </details>
  `;

  container.querySelector("#st-btn-back").addEventListener("click", () => {
    callbacks.onSwitchWidgetView("focus");
  });

  const detailsEl = container.querySelector("#st-protocol-details");
  if (detailsEl) {
    detailsEl.addEventListener("toggle", () => {
      protocolAccordionOpen = detailsEl.open;
    });
  }

  const patch = (obj) => callbacks.onUpdateSettings(obj);

  container.querySelector("#st-eye-toggle").addEventListener("change", (e) => {
    patch({ eye_signals_enabled: e.target.checked });
  });
  container.querySelector("#st-context-toggle").addEventListener("change", (e) => {
    patch({ work_context_enabled: e.target.checked });
  });
  container.querySelector("#st-strategy-select").addEventListener("change", (e) => {
    patch({ sampling_strategy: e.target.value });
  });
  container.querySelector("#st-participant-id").addEventListener("change", (e) => {
    const val = e.target.value.trim();
    if (val) patch({ participant_id: val });
  });
  container.querySelector("#st-chronotype").addEventListener("change", (e) => {
    patch({ chronotype: e.target.value });
  });
  container.querySelector("#st-camera-source").addEventListener("change", (e) => {
    patch({ camera_source: e.target.value });
  });
  container.querySelector("#st-q3-prob").addEventListener("change", (e) => {
    patch({ q3_probability: Number(e.target.value) });
  });
  container.querySelector("#st-anchors").addEventListener("change", (e) => {
    patch({ start_end_anchors_enabled: e.target.checked });
  });
  container.querySelector("#st-vas-badge").addEventListener("change", (e) => {
    patch({ show_vas_numeric_badge: e.target.checked });
  });
  container.querySelector("#st-sleepiness").addEventListener("change", (e) => {
    patch({ sleepiness_item_enabled: e.target.checked });
  });
  container.querySelector("#st-ans-cam").addEventListener("change", (e) => {
    patch({ answer_camera_exploratory: e.target.checked });
  });
  container.querySelector("#st-rf").addEventListener("change", (e) => {
    patch({ reverse_feedback_enabled: e.target.checked });
  });
  container.querySelector("#st-notify").addEventListener("change", (e) => {
    patch({ desktop_notifications_enabled: e.target.checked });
    if (e.target.checked && "Notification" in window && Notification.permission === "default") {
      Notification.requestPermission().catch(() => {});
    }
  });
  container.querySelector("#st-chime").addEventListener("change", (e) => {
    patch({ gentle_chime_enabled: e.target.checked });
  });
  container.querySelector("#st-btn-consent").addEventListener("click", () => {
    const granted = Boolean(ctx.state && ctx.state.eye_consent_granted);
    callbacks.onSetEyeConsent(!granted, granted);
  });
}
