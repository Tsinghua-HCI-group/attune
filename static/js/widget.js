/**
 * Card 01 — Focus Widget (faithful to 01/Focus Widget.png).
 * Deliberately NEVER displays upcoming prompt countdowns (methodological guardrail, ref [9]).
 */

import { ICONS, escapeHtml, formatDurationTimer, pickText } from "./i18n.js";

export function renderFocusWidget(container, ctx) {
  const { state, settings, activities, callbacks } = ctx;
  const lang = settings.language || "bilingual";
  const isRunning = state.status === "running";
  const isPaused = state.status === "paused";
  const isIdle = !state.active_session_id || state.status === "idle";

  const camState = getCameraBadge(state, lang);
  const timerStr = formatDurationTimer(state.elapsed_work_sec);

  const actOptions = (activities || [])
    .map((a) => {
      const label = lang === "zh" ? a.zh : lang === "en" ? a.en : `${a.en} · ${a.zh}`;
      return `<option value="${escapeHtml(a.id)}" ${a.id === state.activity ? "selected" : ""}>${escapeHtml(label)}</option>`;
    })
    .join("");

  const statusPill = isRunning
    ? `<span class="status-badge-inline running">● ${lang === "zh" ? "专注计时中" : "Session active"}</span>`
    : isPaused
      ? `<span class="status-badge-inline paused">❚❚ ${lang === "zh" ? "已暂停" : "Paused"}</span>`
      : `<span class="status-badge-inline">${lang === "zh" ? "准备开始" : "Ready to start"}</span>`;

  const snoozedTag = state.has_snoozed_checkin
    ? `<span class="status-badge-inline paused">${lang === "zh" ? "已稍后提醒" : "Snoozed"}</span>`
    : "";

  container.innerHTML = `
    <div class="card-header">
      <div class="brand-lockup">
        <span class="attune-logo-mark">${ICONS.logo}</span>
        <span class="brand-title">Attune.</span>
      </div>
      <div class="header-icon-group">
        <button class="icon-btn" id="fw-btn-minimize" title="${lang === "zh" ? "切换紧凑浮窗" : "Toggle Compact Widget"}">
          ${ICONS.minus}
        </button>
        <button class="icon-btn" id="fw-btn-settings" title="${lang === "zh" ? "设置" : "Settings"}">
          ${ICONS.close}
        </button>
      </div>
    </div>

    <div class="activity-select-wrap">
      ${ICONS.laptop}
      <select class="activity-select" id="fw-activity-select" aria-label="Current work activity">
        ${actOptions}
      </select>
      <span class="activity-chevron">${ICONS.chevronDown}</span>
    </div>

    <div class="timer-block">
      <div class="timer-display" id="fw-timer-display">${timerStr}</div>
      <div class="timer-subtitle">
        ${statusPill}
        ${snoozedTag}
      </div>
    </div>

    <div class="focus-controls">
      <button class="circle-ctrl primary" id="fw-btn-playpause"
              title="${isRunning ? "Pause session" : isPaused ? "Resume session" : "Start work session"}"
              aria-label="${isRunning ? "Pause" : "Start"}">
        ${isRunning ? ICONS.pause : ICONS.play}
      </button>

      <button class="circle-ctrl secondary" id="fw-btn-stop"
              ${isIdle ? "disabled" : ""}
              title="${lang === "zh" ? "结束本次工作" : "End session"}"
              aria-label="End session">
        ${ICONS.stop}
      </button>

      <button class="circle-ctrl secondary" id="fw-btn-checkin"
              ${isIdle ? "disabled" : ""}
              title="${lang === "zh" ? "自主发起即时自评" : "Self-initiated Check-in"}"
              aria-label="Self-initiated check-in">
        ${ICONS.chat}
      </button>
    </div>

    <div class="card-divider"></div>

    <div class="focus-footer">
      <button class="camera-status-btn" id="fw-btn-camera" title="${lang === "zh" ? "查看眼部信号实时面板" : "Open Eye Signals HUD"}">
        ${ICONS.camera}
        <span class="cam-dot ${camState.dotClass}"></span>
        <span id="fw-camera-label">${escapeHtml(camState.label)}</span>
      </button>

      <button class="wave-nav-btn" id="fw-btn-insights" title="${lang === "zh" ? "个人复盘 Mini Insights" : "Open Mini Insights"}">
        ${ICONS.wave}
      </button>
    </div>
  `;

  container.querySelector("#fw-activity-select").addEventListener("change", (e) => {
    callbacks.onActivityChange(e.target.value);
  });

  container.querySelector("#fw-btn-playpause").addEventListener("click", () => {
    if (isIdle) callbacks.onStartSession();
    else if (isRunning) callbacks.onPauseSession();
    else callbacks.onResumeSession();
  });

  container.querySelector("#fw-btn-stop").addEventListener("click", () => {
    if (!isIdle) callbacks.onEndSession();
  });

  container.querySelector("#fw-btn-checkin").addEventListener("click", () => {
    if (!isIdle) callbacks.onManualCheckin();
  });

  container.querySelector("#fw-btn-camera").addEventListener("click", () => {
    callbacks.onOpenCameraHud();
  });

  container.querySelector("#fw-btn-insights").addEventListener("click", () => {
    callbacks.onSwitchWidgetView("insights");
  });

  container.querySelector("#fw-btn-settings").addEventListener("click", () => {
    callbacks.onSwitchWidgetView("settings");
  });

  container.querySelector("#fw-btn-minimize").addEventListener("click", () => {
    callbacks.onToggleCompactMode();
  });
}

export function updateFocusTimerOnly(container, state, settings) {
  const timerEl = container.querySelector("#fw-timer-display");
  if (timerEl) {
    timerEl.textContent = formatDurationTimer(state.elapsed_work_sec);
  }
  const camLabel = container.querySelector("#fw-camera-label");
  const camDot = container.querySelector(".cam-dot");
  if (camLabel && camDot) {
    const camState = getCameraBadge(state, settings.language || "bilingual");
    camLabel.textContent = camState.label;
    camDot.className = `cam-dot ${camState.dotClass}`;
  }
}

function getCameraBadge(state, lang) {
  if (!state.camera_enabled || state.camera_phase === "off") {
    return { dotClass: "", label: pickText(lang === "bilingual" ? "en" : lang, "Camera Off", "摄像头已关") };
  }
  if (state.camera_phase === "reserve_60s") {
    return { dotClass: "warmup", label: lang === "zh" ? "眼部采样预热" : "Camera On · Warmup" };
  }
  if (
    state.camera_phase === "primary_120s" ||
    state.camera_phase === "live_preview" ||
    state.camera_phase === "answer_exploratory"
  ) {
    return { dotClass: "on", label: lang === "zh" ? "摄像头已开启" : "Camera On" };
  }
  if (state.camera_phase === "await_response") {
    return { dotClass: "standby", label: lang === "zh" ? "等待作答（暂停采集）" : "Camera Paused" };
  }
  return { dotClass: "standby", label: lang === "zh" ? "摄像头待命" : "Camera Standby" };
}
