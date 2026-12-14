/**
 * Attune Main Application Controller
 * Wires Focus Widget (01), Micro Check-ins (02-04), Mini Insights (05), Settings (06),
 * Personal Fatigue Timetable, Live Camera HUD, Daily PVT-B, and Pilot Study Dashboard.
 */

import { AttuneSocket, api } from "./api.js";
import { CameraHudController } from "./camera.js";
import { CheckinFlowController } from "./checkin.js";
import { renderStudyPanel, renderTimetablePanel } from "./dashboard.js";
import { renderMiniInsightsCard } from "./insights.js";
import { PvtController } from "./pvt.js";
import { renderSettingsCard } from "./settings.js";
import { renderFocusWidget, updateFocusTimerOnly } from "./widget.js";

const store = {
  version: "0.9.0",
  settings: {},
  activities: [],
  agentStages: [],
  presets: {},
  participants: [],
  state: {},
  miniInsights: null,
  profile: null,
  studyOverview: null,
  pilotReadiness: null,
  recentCheckins: [],
  recentContextEvents: [],
  pvtRuns: [],
  activeWidgetView: "focus", // focus | checkin | insights | settings
  activeStudioTab: "timetable", // timetable | camera | pvt | study
  compactMode: new URLSearchParams(location.search).get("mode") === "widget",
};

const els = {
  widgetCard: document.getElementById("widget-card"),
  viewFocus: document.getElementById("view-focus"),
  viewCheckin: document.getElementById("view-checkin"),
  viewInsights: document.getElementById("view-insights"),
  viewSettings: document.getElementById("view-settings"),
  panelTimetable: document.getElementById("panel-timetable"),
  panelCamera: document.getElementById("panel-camera"),
  panelPvt: document.getElementById("panel-pvt"),
  panelStudy: document.getElementById("panel-study"),
  participantSelect: document.getElementById("topbar-participant-select"),
  wsConnDot: document.getElementById("ws-conn-dot"),
  toastContainer: document.getElementById("toast-container"),
};

function showToast(msg) {
  while (els.toastContainer.children.length >= 2) {
    els.toastContainer.firstElementChild.remove();
  }
  const div = document.createElement("div");
  div.className = "toast";
  div.textContent = msg;
  els.toastContainer.appendChild(div);
  setTimeout(() => div.remove(), 3000);
}

function playGentleChime() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    [528, 660].forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, now + idx * 0.14);
      gain.gain.exponentialRampToValueAtTime(0.035, now + idx * 0.14 + 0.04);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.14 + 0.28);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + idx * 0.14);
      osc.stop(now + idx * 0.14 + 0.3);
    });
  } catch {
    /* WebAudio blocked before user gesture */
  }
}

function notifyPromptArrived(checkin) {
  if (!checkin) return;
  if (store.settings.gentle_chime_enabled) {
    playGentleChime();
  }
  if (
    store.settings.desktop_notifications_enabled !== false &&
    document.hidden &&
    "Notification" in window &&
    Notification.permission === "granted"
  ) {
    try {
      const lang = store.settings.language || "bilingual";
      const title = lang === "zh" ? "Attune · 即时认知状态自评" : "Attune · Quick Check-in (5–10s)";
      const body =
        lang === "zh"
          ? "仅需 2–3 题，可随时跳过或稍后作答。"
          : "2–3 brief items about your state just before this prompt. Skippable anytime.";
      const n = new Notification(title, { body, tag: checkin.checkin_id, silent: true });
      n.onclick = () => {
        window.focus();
        n.close();
      };
    } catch {
      /* ignore notification restrictions */
    }
  }
}

function syncChromeLanguage() {
  const lang = store.settings.language || "bilingual";
  const isZh = lang === "zh";
  const setTxt = (id, en, zh) => {
    const el = document.getElementById(id);
    if (el) el.textContent = isZh ? zh : en;
  };
  setTxt("topbar-study-badge", `Work Session Study · v${store.version}`, `工作时段预实验 · v${store.version}`);
  setTxt("tab-btn-timetable", "Personal Timetable", "个人疲劳时间表");
  setTxt("tab-btn-camera", "Eye Signals HUD", "眼部信号监控");
  setTxt("tab-btn-pvt", "PVT-B (3 min)", "PVT-B 警觉测试");
  setTxt("tab-btn-study", "Pilot Study & Export", "预实验与数据导出");
  setTxt("nav-pill-focus", "Focus", "专注");
  setTxt("nav-pill-insights", "Insights", "复盘");
  setTxt("nav-pill-settings", "Settings", "设置");
  setTxt("btn-agent-waiting", "Agent Wait", "Agent 等待");
  setTxt(
    "privacy-note-text",
    "Local-only processing · Raw video is never saved",
    "纯本地内存处理 · 绝不保存或上传原始视频"
  );
  const langBtn = document.getElementById("btn-lang-toggle");
  if (langBtn) {
    langBtn.textContent = lang === "zh" ? "中文" : lang === "en" ? "EN" : "EN / 中";
  }
  const modeBtn = document.getElementById("btn-mode-toggle");
  if (modeBtn) {
    modeBtn.textContent = store.compactMode
      ? isZh
        ? "完整工作台"
        : "Full Studio"
      : isZh
        ? "浮窗模式"
        : "Widget Mode";
  }
}

let actionBusy = false;
async function withActionLock(fn) {
  if (actionBusy) return;
  actionBusy = true;
  try {
    return await fn();
  } finally {
    actionBusy = false;
  }
}

// Controllers
let socket = null;

const checkinCtrl = new CheckinFlowController(els.viewCheckin, {
  onStartAnswering: async (id) => {
    try {
      await api.startAnswering(id);
    } catch {
      /* ignore */
    }
  },
  onSubmit: async (id, payload) => {
    try {
      const res = await api.submitCheckin(id, payload);
      store.state = res.state;
      setWidgetView("focus");
      showToast(payload.status === "skipped" ? "Check-in skipped" : "Check-in saved locally");
      await refreshAnalytics();
      renderAllWidget();
    } catch (err) {
      showToast(`Error: ${err.message}`);
    }
  },
  onSnooze: async (id) => {
    try {
      const res = await api.snoozeCheckin(id, 300);
      store.state = res.state;
      setWidgetView("focus");
      showToast("Snoozed for 5 minutes");
      renderAllWidget();
    } catch (err) {
      showToast(`Error: ${err.message}`);
    }
  },
});

const cameraCtrl = new CameraHudController(els.panelCamera, {
  onFrameCaptured: (dataUrl) => {
    const sent = socket && socket.send({ type: "camera_frame", image: dataUrl });
    if (!sent) {
      api.sendCameraFrame(dataUrl).then((tel) => cameraCtrl.onTelemetry(tel)).catch(() => {});
    }
  },
  onTogglePreview: async (enabled) => {
    try {
      store.state = await api.setCameraPreview(enabled);
      cameraCtrl.syncStream(store.state, store.settings);
      cameraCtrl.render();
      renderAllWidget();
    } catch (err) {
      showToast(err.message);
    }
  },
  onSwitchCameraSource: async (source) => {
    await handleUpdateSettings({ camera_source: source });
    showToast(`Camera source: ${source}`);
  },
  onStartCalibration: async () => {
    try {
      if (!store.state.eye_consent_granted) {
        showToast("Please grant local eye sensing consent first");
        return;
      }
      if (!store.state.camera_active) {
        store.state = await api.setCameraPreview(true);
        cameraCtrl.syncStream(store.state, store.settings);
      }
      await api.startCalibration(3.0);
      showToast("Look comfortably at screen for 3s to calibrate open-eye EAR baseline…");
    } catch (err) {
      showToast(err.message);
    }
  },
  onGrantConsent: async () => {
    try {
      const res = await api.setEyeConsent(true, false);
      store.state = res.state;
      cameraCtrl.syncStream(store.state, store.settings);
      renderAll();
      showToast("Local eye sensing consent recorded");
    } catch (err) {
      showToast(err.message);
    }
  },
});

const pvtCtrl = new PvtController(els.panelPvt, {
  onComplete: async (payload) => {
    try {
      const res = await api.createPvtRun(payload);
      const r = res.pvt_run;
      pvtCtrl.setLastSummary(r);
      showToast(`PVT-B saved · Median RT ${r.median_rt_ms ?? "—"} ms · Lapses ${r.lapses_355ms}`);
      await refreshAnalytics();
    } catch (err) {
      showToast(`PVT save error: ${err.message}`);
    }
  },
});

// View & Mode Management
function applyBodyMode() {
  document.body.classList.toggle("mode-widget", store.compactMode);
  document.body.classList.toggle("mode-studio", !store.compactMode);
  syncChromeLanguage();
}

function setWidgetView(view) {
  store.activeWidgetView = view;
  const map = {
    focus: els.viewFocus,
    checkin: els.viewCheckin,
    insights: els.viewInsights,
    settings: els.viewSettings,
  };
  Object.entries(map).forEach(([k, el]) => {
    el.classList.toggle("active", k === view);
  });
  els.widgetCard.classList.toggle("prompt-attention-ring", view === "checkin");

  document.querySelectorAll(".nav-pill").forEach((pill) => {
    pill.classList.toggle("active", pill.dataset.widgetView === view);
  });
}

function setStudioTab(tab) {
  store.activeStudioTab = tab;
  if (store.compactMode) {
    store.compactMode = false;
    applyBodyMode();
  }
  const map = {
    timetable: els.panelTimetable,
    camera: els.panelCamera,
    pvt: els.panelPvt,
    study: els.panelStudy,
  };
  Object.entries(map).forEach(([k, el]) => el.classList.toggle("active", k === tab));
  document.querySelectorAll(".studio-tab").forEach((btn) => {
    const active = btn.dataset.tab === tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  if (tab === "camera") cameraCtrl.render();
  if (tab === "pvt") pvtCtrl.render();
}

// Actions
async function handleUpdateSettings(patch) {
  try {
    store.settings = await api.updateSettings(patch);
    const boot = await api.bootstrap();
    store.participants = boot.participants;
    store.state = boot.state;
    populateParticipantSelect();
    cameraCtrl.syncStream(store.state, store.settings);
    await refreshAnalytics();
    renderAll();
  } catch (err) {
    showToast(`Settings error: ${err.message}`);
  }
}

async function handleSeedDemo() {
  try {
    const res = await api.seedDemo();
    showToast(`Seeded pilot demo: ${res.seeded.participants} participants, ${res.seeded.sessions} sessions`);
    const boot = await api.bootstrap();
    store.participants = boot.participants;
    populateParticipantSelect();
    await refreshAnalytics();
    renderAll();
  } catch (err) {
    showToast(err.message);
  }
}

async function handleClearDemo() {
  try {
    await api.clearDemo();
    showToast("Demo data cleared (real study rows preserved)");
    await refreshAnalytics();
    renderAll();
  } catch (err) {
    showToast(err.message);
  }
}

async function refreshAnalytics() {
  const pid = store.settings.participant_id || "P01";
  const [mini, prof, overview, readiness, checkinsRes, eventsRes, pvtRes] = await Promise.all([
    api.getMiniInsights(pid),
    api.getPersonalProfile(pid),
    api.getStudyOverview(),
    api.getPilotReadiness(),
    api.listCheckins(pid),
    api.listContextEvents(pid),
    api.listPvtRuns(pid),
  ]);
  store.miniInsights = mini;
  store.profile = prof;
  store.studyOverview = overview;
  store.pilotReadiness = readiness;
  store.recentCheckins = checkinsRes.checkins || [];
  store.recentContextEvents = eventsRes.events || [];
  store.pvtRuns = pvtRes.pvt_runs || [];
  pvtCtrl.setHistory(store.pvtRuns);
  renderWorkspacePanels();
  renderMiniInsightsCard(els.viewInsights, getWidgetCtx());
}

function getWidgetCtx() {
  return {
    state: store.state,
    settings: store.settings,
    activities: store.activities,
    agentStages: store.agentStages,
    presets: store.presets,
    miniInsights: store.miniInsights,
    callbacks: {
      onActivityChange: async (activity, agentStage) => {
        store.state = await api.setActivity(activity, agentStage);
        renderAllWidget();
      },
      onStartSession: () =>
        withActionLock(async () => {
          store.state = await api.startSession({ activity: store.state.activity || "research_writing" });
          cameraCtrl.syncStream(store.state, store.settings);
          syncActiveCheckinUI();
          renderAllWidget();
          showToast(store.settings.language === "zh" ? "已开始专注时段" : "Work session started");
        }),
      onPauseSession: () =>
        withActionLock(async () => {
          store.state = await api.pauseSession({ reason: "break" });
          cameraCtrl.syncStream(store.state, store.settings);
          renderAllWidget();
        }),
      onResumeSession: () =>
        withActionLock(async () => {
          store.state = await api.resumeSession();
          cameraCtrl.syncStream(store.state, store.settings);
          renderAllWidget();
        }),
      onEndSession: () =>
        withActionLock(async () => {
          store.state = await api.endSession(true);
          cameraCtrl.syncStream(store.state, store.settings);
          syncActiveCheckinUI();
          await refreshAnalytics();
          renderAllWidget();
          showToast(store.settings.language === "zh" ? "本次工作已结束并保存" : "Session ended & saved");
        }),
      onManualCheckin: () =>
        withActionLock(async () => {
          try {
            const res = await api.triggerManualCheckin({ trigger_type: "self_initiated" });
            if (res.checkin) {
              store.state.active_checkin = res.checkin;
              syncActiveCheckinUI();
            }
          } catch (err) {
            showToast(err.message);
          }
        }),
      onOpenCameraHud: () => {
        setStudioTab("camera");
      },
      onSwitchWidgetView: (v) => setWidgetView(v),
      onOpenFullTimetable: () => setStudioTab("timetable"),
      onToggleCompactMode: () => {
        store.compactMode = !store.compactMode;
        applyBodyMode();
      },
      onResumeSnoozed: async (cid) => {
        if (!cid) return;
        try {
          const res = await api.resumeSnoozedCheckin(cid);
          store.state = res.state;
          syncActiveCheckinUI();
          renderAllWidget();
        } catch (err) {
          showToast(err.message);
        }
      },
      onSaveBookmark: async (text, reason) => {
        try {
          store.state = await api.updateResumeBookmark(text, reason);
          renderAllWidget();
          if (text && text.trim()) showToast("Return-to-task bookmark saved");
        } catch (err) {
          showToast(err.message);
        }
      },
      onSetEyeConsent: async (granted, purge) => {
        try {
          const res = await api.setEyeConsent(granted, purge);
          store.state = res.state;
          cameraCtrl.syncStream(store.state, store.settings);
          renderAll();
          showToast(
            granted
              ? "Local eye sensing consent recorded"
              : `Eye sensing consent revoked${res.participant?.purged_eye_samples ? ` (${res.participant.purged_eye_samples} samples purged)` : ""}`
          );
        } catch (err) {
          showToast(err.message);
        }
      },
      onUpdateSettings: handleUpdateSettings,
    },
  };
}

function syncActiveCheckinUI() {
  const active = store.state.active_checkin;
  if (active && ["pending", "answering"].includes(active.status)) {
    checkinCtrl.load(active, store.settings);
    setWidgetView("checkin");
  } else if (store.activeWidgetView === "checkin") {
    checkinCtrl.load(null, store.settings);
    setWidgetView("focus");
  }
}

function renderAllWidget() {
  const ctx = getWidgetCtx();
  renderFocusWidget(els.viewFocus, ctx);
  renderMiniInsightsCard(els.viewInsights, ctx);
  renderSettingsCard(els.viewSettings, ctx);
}

function renderWorkspacePanels() {
  renderTimetablePanel(els.panelTimetable, {
    profile: store.profile,
    settings: store.settings,
    activities: store.activities,
    callbacks: {
      onSeedDemo: handleSeedDemo,
      onSaveSessionNote: async (sid, note) => {
        try {
          await api.updateSessionNotes(sid, note);
          showToast("Session note saved");
        } catch (err) {
          showToast(err.message);
        }
      },
    },
  });
  cameraCtrl.render();
  renderStudyPanel(els.panelStudy, {
    profile: store.profile,
    studyOverview: store.studyOverview,
    pilotReadiness: store.pilotReadiness,
    recentCheckins: store.recentCheckins,
    recentContextEvents: store.recentContextEvents,
    settings: store.settings,
    callbacks: {
      onSeedDemo: handleSeedDemo,
      onClearDemo: handleClearDemo,
      onTriggerReverseFeedback: async () => {
        if (!store.state.active_session_id) {
          showToast("Start a work session first to test Reverse Feedback");
          return;
        }
        const res = await api.triggerManualCheckin({
          trigger_type: "reverse_feedback",
          reverse_feedback: true,
        });
        if (res.checkin) {
          store.state.active_checkin = res.checkin;
          syncActiveCheckinUI();
        }
      },
    },
  });
}

function renderAll() {
  applyBodyMode();
  renderAllWidget();
  renderWorkspacePanels();
  syncActiveCheckinUI();
}

function populateParticipantSelect() {
  const cur = store.settings.participant_id || "P01";
  const ids = new Set((store.participants || []).map((p) => p.participant_id));
  ids.add(cur);
  els.participantSelect.innerHTML = Array.from(ids)
    .sort()
    .map((id) => `<option value="${id}" ${id === cur ? "selected" : ""}>${id}</option>`)
    .join("");
}

// Privacy-safe passive work context monitor (event cadence & tab visibility ONLY — never captures keys or screen)
function initPassiveContextTracker() {
  let keyEventsInWindow = 0;
  let pointerMovesInWindow = 0;

  window.addEventListener("keydown", () => {
    keyEventsInWindow += 1;
  });
  window.addEventListener("pointerdown", () => {
    pointerMovesInWindow += 1;
  });

  document.addEventListener("visibilitychange", () => {
    if (!store.state.active_session_id || !store.settings.work_context_enabled) return;
    api
      .postContextEvent(document.hidden ? "window_blur" : "window_focus", { hidden: document.hidden }, false)
      .catch(() => {});
  });

  setInterval(() => {
    if (!store.state.active_session_id || store.state.status !== "running" || !store.settings.work_context_enabled) {
      keyEventsInWindow = 0;
      pointerMovesInWindow = 0;
      return;
    }
    const payload = { key_events_60s: keyEventsInWindow, click_events_60s: pointerMovesInWindow };
    keyEventsInWindow = 0;
    pointerMovesInWindow = 0;
    api.postContextEvent("input_cadence", payload, false).catch(() => {});
  }, 60000);
}

function bindGlobalEvents() {
  document.querySelectorAll(".studio-tab").forEach((btn) => {
    btn.addEventListener("click", () => setStudioTab(btn.dataset.tab));
  });

  document.querySelectorAll(".nav-pill").forEach((pill) => {
    pill.addEventListener("click", () => setWidgetView(pill.dataset.widgetView));
  });

  els.participantSelect.addEventListener("change", (e) => {
    handleUpdateSettings({ participant_id: e.target.value });
  });

  document.getElementById("btn-lang-toggle").addEventListener("click", () => {
    const order = ["bilingual", "en", "zh"];
    const next = order[(order.indexOf(store.settings.language || "bilingual") + 1) % order.length];
    handleUpdateSettings({ language: next });
    showToast(`Language: ${next}`);
  });

  document.getElementById("btn-mode-toggle").addEventListener("click", () => {
    store.compactMode = !store.compactMode;
    applyBodyMode();
  });

  document.getElementById("btn-back-studio").addEventListener("click", () => {
    store.compactMode = false;
    applyBodyMode();
  });

  document.getElementById("btn-agent-waiting").addEventListener("click", async () => {
    try {
      const res = await api.postContextEvent("agent_waiting", { source: "quick_button" }, true);
      if (res.triggered_checkin) {
        store.state.active_checkin = res.triggered_checkin;
        syncActiveCheckinUI();
        showToast("Agent waiting logged — quick check-in opened");
      } else {
        showToast("Agent waiting context event logged");
      }
    } catch (err) {
      showToast(err.message);
    }
  });

  window.addEventListener("keydown", (e) => {
    if (store.activeStudioTab === "pvt" && pvtCtrl.running) {
      pvtCtrl.handleKeydown(e);
      return;
    }
    if (store.activeWidgetView === "checkin") {
      checkinCtrl.handleKeydown(e);
      return;
    }
    if (
      store.activeStudioTab === "camera" &&
      (e.key === "c" || e.key === "C") &&
      !["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)
    ) {
      cameraCtrl.callbacks.onStartCalibration();
    }
  });
}

async function init() {
  bindGlobalEvents();
  initPassiveContextTracker();

  const boot = await api.bootstrap();
  store.version = boot.version || store.version;
  store.settings = boot.settings;
  store.activities = boot.activities;
  store.agentStages = boot.agent_stages || [];
  store.presets = boot.sampling_presets;
  store.participants = boot.participants;
  store.state = boot.state;
  store.miniInsights = boot.mini_insights;

  populateParticipantSelect();
  cameraCtrl.syncStream(store.state, store.settings);
  await refreshAnalytics();
  renderAll();

  socket = new AttuneSocket(
    (msg) => {
      if (msg.type === "tick" || msg.type === "state" || msg.type === "session_updated") {
        const prevPhase = store.state.camera_phase;
        const prevStatus = store.state.status;
        const prevCheckinId = store.state.active_checkin?.checkin_id;
        store.state = msg.data;
        if (store.state.telemetry) {
          cameraCtrl.onTelemetry(store.state.telemetry);
        }
        cameraCtrl.syncStream(store.state, store.settings);

        if (msg.type === "tick" && prevStatus === store.state.status && prevCheckinId === store.state.active_checkin?.checkin_id) {
          updateFocusTimerOnly(els.viewFocus, store.state, store.settings);
          if (prevPhase !== store.state.camera_phase && store.activeStudioTab === "camera") {
            cameraCtrl.render();
          }
        } else {
          renderAllWidget();
          syncActiveCheckinUI();
        }
      } else if (msg.type === "telemetry") {
        cameraCtrl.onTelemetry(msg.data);
      } else if (msg.type === "checkin_prompt") {
        store.state.active_checkin = msg.data;
        syncActiveCheckinUI();
        notifyPromptArrived(msg.data);
        showToast(store.settings.language === "zh" ? "即时认知状态自评已就绪" : "Quick cognitive check-in ready");
      } else if (msg.type === "checkin_expired") {
        store.state.active_checkin = null;
        syncActiveCheckinUI();
        refreshAnalytics();
        showToast("Previous check-in expired after 15 min (logged without imputation)");
      } else if (msg.type === "settings_updated") {
        store.settings = msg.data;
        cameraCtrl.syncStream(store.state, store.settings);
        renderAllWidget();
      }
    },
    (online) => {
      els.wsConnDot.className = `conn-dot ${online ? "online" : "offline"}`;
    }
  );
  socket.connect();
}

init().catch((err) => {
  console.error("Attune boot failed:", err);
  showToast(`Failed to connect to local Attune server: ${err.message}`);
});
