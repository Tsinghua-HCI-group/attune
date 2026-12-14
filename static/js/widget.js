/**
 * Card 01 — Focus Widget (faithful to 01/Focus Widget.png).
 * Deliberately NEVER displays upcoming prompt countdowns (methodological guardrail, ref [9]).
 */

import { ICONS, escapeHtml, formatDurationTimer, pickText } from "./i18n.js";

export function renderFocusWidget(container, ctx) {
  const { state, settings, activities, agentStages, callbacks } = ctx;
  const lang = settings.language || "bilingual";
  const isRunning = state.status === "running";
  const isPaused = state.status === "paused";
  const isIdle = !state.active_session_id || state.status === "idle";

  // Preserve active typing inside break-resume bookmark input when background updates arrive
  const activeInput = container.querySelector("#fw-bookmark-input");
  if (activeInput && document.activeElement === activeInput && isPaused) {
    updateFocusTimerOnly(container, state, settings);
    return;
  }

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
      ? `<span class="status-badge-inline paused">|| ${lang === "zh" ? "已暂停" : "Paused"}</span>`
      : `<span class="status-badge-inline">${lang === "zh" ? "准备开始" : "Ready to start"}</span>`;

  const snoozedTag = state.has_snoozed_checkin
    ? `<button type="button" class="status-badge-inline paused clickable-pill" id="fw-btn-resume-snooze" title="Answer snoozed check-in now">${lang === "zh" ? "已稍后 · 点击作答" : "Snoozed · Answer now"}</button>`
    : "";

  const ownerMismatch =
    state.active_participant_id &&
    state.viewing_participant_id &&
    state.active_participant_id !== state.viewing_participant_id
      ? `<span class="status-badge-inline paused">${lang === "zh" ? `当前计时归属 ${escapeHtml(state.active_participant_id)}` : `Recording: ${escapeHtml(state.active_participant_id)}`}</span>`
      : "";

  const showAgentRow = state.activity === "ai_collab" || (state.agent_stage && state.agent_stage !== "none");
  const agentOptions = (agentStages || [])
    .map((s) => {
      const label = lang === "zh" ? s.zh : lang === "en" ? s.en : `${s.en} · ${s.zh}`;
      return `<option value="${escapeHtml(s.id)}" ${s.id === (state.agent_stage || "none") ? "selected" : ""}>${escapeHtml(label)}</option>`;
    })
    .join("");
  const agentRowHtml = showAgentRow
    ? `
      <div class="agent-stage-row">
        <span class="agent-stage-label">${lang === "zh" ? "AI 协作阶段" : "Agent Stage"}</span>
        <select class="agent-stage-select" id="fw-agent-stage-select" aria-label="AI agent stage">
          ${agentOptions}
        </select>
      </div>
    `
    : "";

  const breakBookmarkBox = isPaused
    ? `
      <div class="bookmark-card">
        <div class="bookmark-header">
          <span>${lang === "zh" ? "休息上下文备忘（可选）" : "Return-to-task bookmark (optional)"}</span>
          <div class="bookmark-reasons">
            <button type="button" class="reason-chip ${(state.last_pause_reason || "break") === "break" ? "active" : ""}" data-reason="break">${lang === "zh" ? "休息" : "Break"}</button>
            <button type="button" class="reason-chip ${state.last_pause_reason === "meeting" ? "active" : ""}" data-reason="meeting">${lang === "zh" ? "会议/打断" : "Meeting"}</button>
          </div>
        </div>
        <div class="bookmark-input-row">
          <input type="text" id="fw-bookmark-input" maxlength="120"
                 value="${escapeHtml(state.last_resume_bookmark || "")}"
                 placeholder="${lang === "zh" ? "回来后第一步要做什么..." : "Next step when I return..."}" />
          <button type="button" class="bookmark-save-btn" id="fw-bookmark-save">${lang === "zh" ? "保存" : "Save"}</button>
        </div>
      </div>
    `
    : isRunning && state.last_resume_bookmark
      ? `
      <div class="resume-anchor-bar">
        <div class="resume-anchor-text">
          <strong>${lang === "zh" ? "恢复提示：" : "Next step:"}</strong>
          <span>${escapeHtml(state.last_resume_bookmark)}</span>
        </div>
        <button type="button" class="icon-btn" id="fw-bookmark-clear" title="${lang === "zh" ? "清除恢复提示" : "Dismiss"}">${ICONS.close}</button>
      </div>
    `
      : "";

  const consentStrip =
    state.camera_enabled && !state.eye_consent_granted
      ? `
      <div class="consent-strip">
        <span>${lang === "zh" ? "启用眼部特征需先确认本地隐私同意（不存视频）" : "Local eye sensing requires consent (zero raw video saved)"}</span>
        <button type="button" class="consent-agree-btn" id="fw-btn-consent-agree">${lang === "zh" ? "同意开启" : "Agree"}</button>
      </div>
    `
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
    ${agentRowHtml}

    <div class="timer-block">
      <div class="timer-display" id="fw-timer-display">${timerStr}</div>
      <div class="timer-subtitle">
        ${statusPill}
        ${ownerMismatch}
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

    ${breakBookmarkBox}
    ${consentStrip}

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
    const nextAct = e.target.value;
    const nextStage = nextAct === "ai_collab" && (!state.agent_stage || state.agent_stage === "none") ? "prompting" : state.agent_stage;
    callbacks.onActivityChange(nextAct, nextStage);
  });

  const agentSel = container.querySelector("#fw-agent-stage-select");
  if (agentSel) {
    agentSel.addEventListener("change", (e) => {
      callbacks.onActivityChange(state.activity, e.target.value);
    });
  }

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

  const resumeSnoozeBtn = container.querySelector("#fw-btn-resume-snooze");
  if (resumeSnoozeBtn) {
    resumeSnoozeBtn.addEventListener("click", () => {
      callbacks.onResumeSnoozed(state.snoozed_checkin_id);
    });
  }

  const saveBookmarkBtn = container.querySelector("#fw-bookmark-save");
  const bookmarkInput = container.querySelector("#fw-bookmark-input");
  if (saveBookmarkBtn && bookmarkInput) {
    const doSave = () => callbacks.onSaveBookmark(bookmarkInput.value, state.last_pause_reason || "break");
    saveBookmarkBtn.addEventListener("click", doSave);
    bookmarkInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") doSave();
    });
  }

  container.querySelectorAll(".reason-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const textVal = bookmarkInput ? bookmarkInput.value : state.last_resume_bookmark;
      callbacks.onSaveBookmark(textVal || "", btn.dataset.reason);
    });
  });

  const clearBookmarkBtn = container.querySelector("#fw-bookmark-clear");
  if (clearBookmarkBtn) {
    clearBookmarkBtn.addEventListener("click", () => {
      callbacks.onSaveBookmark("", state.last_pause_reason);
    });
  }

  const agreeConsentBtn = container.querySelector("#fw-btn-consent-agree");
  if (agreeConsentBtn) {
    agreeConsentBtn.addEventListener("click", () => {
      callbacks.onSetEyeConsent(true, false);
    });
  }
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
  if (state.camera_phase === "consent_required" || !state.eye_consent_granted) {
    return { dotClass: "warmup", label: lang === "zh" ? "待确认隐私同意" : "Consent Needed" };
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
