/**
 * Local REST + WebSocket API client for Attune.
 */

export async function apiRequest(path, options = {}) {
  const opts = {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  };
  if (opts.body && typeof opts.body !== "string") {
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(path, opts);
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { raw: text };
  }
  if (!resp.ok) {
    throw new Error((data && data.error) || `HTTP ${resp.status}`);
  }
  return data;
}

export const api = {
  bootstrap: () => apiRequest("/api/bootstrap"),
  updateSettings: (patch) => apiRequest("/api/settings", { method: "PATCH", body: patch }),
  startSession: (payload) => apiRequest("/api/session/start", { method: "POST", body: payload }),
  pauseSession: (payload = {}) => apiRequest("/api/session/pause", { method: "POST", body: payload }),
  resumeSession: () => apiRequest("/api/session/resume", { method: "POST" }),
  updateResumeBookmark: (resume_bookmark, reason) =>
    apiRequest("/api/session/bookmark", { method: "PATCH", body: { resume_bookmark, reason } }),
  setEyeConsent: (granted, purge_eye_samples = false) =>
    apiRequest("/api/consent/eye", { method: "POST", body: { granted, purge_eye_samples } }),
  endSession: (create_end_anchor = true) =>
    apiRequest("/api/session/end", { method: "POST", body: { create_end_anchor } }),
  setActivity: (activity, agent_stage) =>
    apiRequest("/api/session/activity", { method: "PATCH", body: { activity, agent_stage } }),
  updateSessionNotes: (session_id, notes) =>
    apiRequest(`/api/sessions/${session_id}/notes`, { method: "PATCH", body: { notes } }),
  triggerManualCheckin: (payload = {}) =>
    apiRequest("/api/checkins/manual", { method: "POST", body: payload }),
  startAnswering: (id) => apiRequest(`/api/checkins/${id}/start`, { method: "POST" }),
  submitCheckin: (id, payload) =>
    apiRequest(`/api/checkins/${id}/submit`, { method: "POST", body: payload }),
  snoozeCheckin: (id, snooze_sec = 300) =>
    apiRequest(`/api/checkins/${id}/snooze`, { method: "POST", body: { snooze_sec } }),
  resumeSnoozedCheckin: (id) =>
    apiRequest(`/api/checkins/${id}/resume-snooze`, { method: "POST" }),
  postContextEvent: (event_type, payload = {}, allow_event_prompt = false) =>
    apiRequest("/api/events/context", {
      method: "POST",
      body: { event_type, payload, allow_event_prompt },
    }),
  listContextEvents: (participant_id) =>
    apiRequest(`/api/events/context?participant_id=${encodeURIComponent(participant_id || "")}`),
  setCameraPreview: (enabled) =>
    apiRequest("/api/camera/preview", { method: "POST", body: { enabled } }),
  startCalibration: (duration_sec = 3.0) =>
    apiRequest("/api/camera/calibrate", { method: "POST", body: { duration_sec } }),
  sendCameraFrame: (image) =>
    apiRequest("/api/camera/frame", { method: "POST", body: { image } }),
  getMiniInsights: (participant_id) =>
    apiRequest(`/api/insights/mini?participant_id=${encodeURIComponent(participant_id || "")}`),
  getPersonalProfile: (participant_id) =>
    apiRequest(`/api/insights/profile?participant_id=${encodeURIComponent(participant_id || "")}`),
  getStudyOverview: () => apiRequest("/api/insights/study-overview"),
  getPilotReadiness: () => apiRequest("/api/insights/readiness"),
  listCheckins: (participant_id) =>
    apiRequest(`/api/checkins?participant_id=${encodeURIComponent(participant_id || "")}`),
  createPvtRun: (payload) => apiRequest("/api/pvt", { method: "POST", body: payload }),
  listPvtRuns: (participant_id) =>
    apiRequest(`/api/pvt?participant_id=${encodeURIComponent(participant_id || "")}`),
  seedDemo: () => apiRequest("/api/demo/seed", { method: "POST" }),
  clearDemo: () => apiRequest("/api/demo/clear", { method: "DELETE" }),
  debugSchedule: () => apiRequest("/api/session/debug-schedule"),
};

export class AttuneSocket {
  constructor(onMessage, onStatus) {
    this.onMessage = onMessage;
    this.onStatus = onStatus;
    this.ws = null;
    this.closed = false;
    this.reconnectTimer = null;
  }

  connect() {
    if (this.closed) return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${location.host}/ws`;
    try {
      this.ws = new WebSocket(url);
    } catch {
      this._scheduleReconnect();
      return;
    }

    this.ws.onopen = () => {
      if (this.onStatus) this.onStatus(true);
    };

    this.ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (this.onMessage) this.onMessage(msg);
      } catch {
        // ignore malformed frame
      }
    };

    this.ws.onclose = () => {
      if (this.onStatus) this.onStatus(false);
      this._scheduleReconnect();
    };

    this.ws.onerror = () => {
      if (this.onStatus) this.onStatus(false);
    };
  }

  send(obj) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(obj));
      return true;
    }
    return false;
  }

  _scheduleReconnect() {
    if (this.closed || this.reconnectTimer) return;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, 2000);
  }
}
