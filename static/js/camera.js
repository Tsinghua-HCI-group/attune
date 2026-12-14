/**
 * Live Eye Signals HUD (matching PPTX Slide 6 webcam demo + Slide 9 synchronization timeline).
 * Captures frames locally via browser getUserMedia ONLY when camera is active, streams to localhost WS,
 * renders green face box & yellow eye/nose/mouth landmarks, and discards all raw frames immediately.
 */

import { renderLiveEarTimelineSVG } from "./charts.js";
import { escapeHtml } from "./i18n.js";

export class CameraHudController {
  constructor(container, callbacks) {
    this.container = container;
    this.callbacks = callbacks;
    this.videoEl = document.getElementById("hidden-webcam-video");
    this.hiddenCanvas = document.getElementById("hidden-webcam-canvas");
    this.stream = null;
    this.captureTimer = null;
    this.frameInFlight = false;
    this.frameInFlightSince = 0;
    this.camError = null;
    this.earHistory = [];
    this.lastState = null;
    this.lastSettings = null;
    this.lastTelemetry = null;
  }

  syncStream(state, settings) {
    this.lastState = state;
    this.lastSettings = settings;
    const wantBrowserCam =
      Boolean(settings.eye_signals_enabled) &&
      settings.camera_source === "browser" &&
      Boolean(state.camera_active);

    if (wantBrowserCam && !this.stream) {
      this._startBrowserCamera();
    } else if (!wantBrowserCam && this.stream) {
      this._stopBrowserCamera();
    }
  }

  async _startBrowserCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      this.camError = "Browser camera API unavailable; switch Camera Input to Synthetic Simulator to test.";
      this.render();
      return;
    }
    try {
      this.camError = null;
      this.stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15, max: 30 } },
        audio: false,
      });
      this.videoEl.srcObject = this.stream;
      await this.videoEl.play().catch(() => {});
      if (!this.captureTimer) {
        this.captureTimer = setInterval(() => this._captureAndSendFrame(), 160);
      }
      this.render();
    } catch (err) {
      this.camError = `Camera access denied or unavailable (${err.message || err.name}). You can switch to Synthetic Simulator below.`;
      this._stopBrowserCamera();
      this.render();
    }
  }

  _stopBrowserCamera() {
    if (this.captureTimer) {
      clearInterval(this.captureTimer);
      this.captureTimer = null;
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.videoEl) {
      this.videoEl.srcObject = null;
    }
  }

  _captureAndSendFrame() {
    if (!this.stream || !this.videoEl || this.videoEl.readyState < 2) return;
    const now = performance.now();
    // Backpressure guard: skip frame if previous frame is still processing (1.5s safety reset)
    if (this.frameInFlight && now - this.frameInFlightSince < 1500) return;
    this.frameInFlight = true;
    this.frameInFlightSince = now;
    const ctx = this.hiddenCanvas.getContext("2d");
    ctx.drawImage(this.videoEl, 0, 0, this.hiddenCanvas.width, this.hiddenCanvas.height);
    const dataUrl = this.hiddenCanvas.toDataURL("image/jpeg", 0.65);
    this.callbacks.onFrameCaptured(dataUrl);
  }

  onTelemetry(tel) {
    if (!tel) return;
    this.frameInFlight = false;
    this.lastTelemetry = tel;
    this.earHistory.push({
      is_valid: tel.is_valid,
      ear_avg: tel.ear_avg,
      perclos_60s: tel.perclos_60s,
      ts: tel.timestamp_ms,
    });
    if (this.earHistory.length > 90) this.earHistory.shift();
    this._updateLiveElements();
  }

  render() {
    const state = this.lastState || {};
    const settings = this.lastSettings || {};
    const tel = this.lastTelemetry || state.telemetry || {};
    const phase = state.camera_phase || "off";
    const isPreview = Boolean(state.preview_camera_requested);

    const facingText = tel.facing_screen
      ? "Facing screen"
      : state.camera_active
        ? "Not facing screen / Searching face"
        : "Camera Standby (activates T − 180s before prompt)";
    const earLine =
      tel.ear_avg !== null && tel.ear_avg !== undefined
        ? `EAR: ${Number(tel.ear_avg).toFixed(3)}  (L ${Number(tel.ear_left).toFixed(3)}, R ${Number(tel.ear_right).toFixed(3)})`
        : "EAR: —  (waiting for valid frames)";
    const perclosLine =
      tel.perclos_60s !== null && tel.perclos_60s !== undefined
        ? `PERCLOS 60s: ${Number(tel.perclos_60s).toFixed(1)}%  (valid ${Number(tel.valid_sec_60s || 0).toFixed(1)}s) · Blinks: ${tel.blink_rate_60s ?? "—"}/m · Prolonged >=400ms: ${tel.prolonged_closures_60s ?? 0}`
        : `PERCLOS 60s: —  (valid ${Number(tel.valid_sec_60s || 0).toFixed(1)}s)`;

    const calStatus = tel.calibrating
      ? `Calibrating baseline… ${Math.round((tel.calibration_progress || 0) * 100)}%`
      : `Baseline EAR: ${Number(tel.ear_baseline || 0.31).toFixed(3)} · Closure thresh: ${Number(tel.closure_threshold || 0.223).toFixed(3)} · Blink dur: ${tel.mean_blink_dur_ms_60s ?? "—"} ms`;

    const consentBanner =
      !state.eye_consent_granted
        ? `
          <div class="disclaimer-banner" style="margin-bottom:14px;border-left-color:var(--status-amber);display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <div>
              <strong>Informed Consent Required:</strong> Eye sensing stays 100% local in memory (raw video is never recorded or uploaded). You can pause or revoke consent at any time.
            </div>
            <button class="btn-primary" id="cam-btn-grant-consent">Agree &amp; Enable Local Eye Sensing</button>
          </div>
        `
        : "";

    this.container.innerHTML = `
      <div class="panel-card">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Live Eye Signals HUD (EAR &amp; PERCLOS)</h2>
            <p class="panel-subtitle">
              Real-time eyelid geometry proxy (Soukupová &amp; Čech 2016) · Algorithm: <strong>${escapeHtml(tel.algorithm || "opencv")}</strong>
            </p>
          </div>
          <div class="hud-controls">
            <button class="ghost-btn" id="cam-toggle-preview">
              ${isPreview ? "Stop Live Preview" : "Start Live Preview"}
            </button>
            <button class="ghost-btn" id="cam-toggle-sim">
              ${settings.camera_source === "simulator" ? "Use Browser Webcam" : "Use Synthetic Simulator"}
            </button>
            <button class="btn-primary" id="cam-btn-calibrate">
              C: Recalibrate (3s)
            </button>
          </div>
        </div>

        ${consentBanner}

        <div class="hud-shell">
          <div class="hud-header">
            <div class="hud-facing ${tel.facing_screen ? "" : "not-facing"}" id="hud-facing">${escapeHtml(facingText)}</div>
            <div class="hud-metrics-line" id="hud-ear">${escapeHtml(earLine)}</div>
            <div class="hud-metrics-line" id="hud-perclos">${escapeHtml(perclosLine)}</div>
            <div class="hud-hint-line">
              <span id="hud-cal-status">${escapeHtml(calStatus)}</span>
              <span>Privacy: Raw frames stay in RAM &amp; are discarded immediately</span>
            </div>
          </div>

          <div class="hud-viewport">
            <canvas id="hud-overlay-canvas" width="640" height="360"></canvas>
          </div>
        </div>

        ${
          this.camError
            ? `<div class="disclaimer-banner" style="margin-top:12px;border-left-color:var(--status-amber);">${escapeHtml(this.camError)}</div>`
            : ""
        }
      </div>

      <div class="panel-card">
        <div class="panel-header">
          <div>
            <h3 class="panel-title">Synchronized Pre-Prompt Camera Protocol (Slide 9)</h3>
            <p class="panel-subtitle">One clock links pre-prompt eye behavior to the participant's immediate report; missing frames are NEVER counted as eye closure.</p>
          </div>
          <span class="studio-pill">Current phase: ${escapeHtml(phase)}</span>
        </div>

        <div class="sync-timeline">
          <div class="sync-stage ${phase === "reserve_60s" ? "active" : ""}">
            <div class="sync-stage-time">T − 180s → T − 120s</div>
            <div class="sync-stage-title">Camera On · Reserve</div>
            <div class="sync-stage-desc">60s stabilization &amp; valid-frame check before primary window.</div>
          </div>
          <div class="sync-stage ${phase === "primary_120s" ? "active" : ""}">
            <div class="sync-stage-time">T − 120s → T</div>
            <div class="sync-stage-title">Camera On · Primary Window</div>
            <div class="sync-stage-desc">Main 120s eye feature window (EAR 30s/120s, PERCLOS 60s/120s).</div>
          </div>
          <div class="sync-stage ${phase === "await_response" ? "active" : ""}">
            <div class="sync-stage-time">T · Prompt Fires</div>
            <div class="sync-stage-title">Camera Off · Await Reply</div>
            <div class="sync-stage-desc">Primary analysis uses replies started ≤ 5 min; expires at 15 min.</div>
          </div>
          <div class="sync-stage ${phase === "answer_exploratory" ? "active" : ""}">
            <div class="sync-stage-time">Answer Starts → Submit</div>
            <div class="sync-stage-title">Exploratory Answer Cam</div>
            <div class="sync-stage-desc">Optional ~30s exploratory comparison window during survey reply.</div>
          </div>
        </div>

        <div style="margin-top:16px;" id="hud-ear-chart">
          ${renderLiveEarTimelineSVG(this.earHistory, tel.closure_threshold)}
        </div>
      </div>
    `;

    this.container.querySelector("#cam-toggle-preview").addEventListener("click", () => {
      this.callbacks.onTogglePreview(!isPreview);
    });
    this.container.querySelector("#cam-toggle-sim").addEventListener("click", () => {
      const nextSrc = settings.camera_source === "simulator" ? "browser" : "simulator";
      this.callbacks.onSwitchCameraSource(nextSrc);
    });
    this.container.querySelector("#cam-btn-calibrate").addEventListener("click", () => {
      this.callbacks.onStartCalibration();
    });
    const grantBtn = this.container.querySelector("#cam-btn-grant-consent");
    if (grantBtn) {
      grantBtn.addEventListener("click", () => this.callbacks.onGrantConsent());
    }

    this._drawOverlayCanvas();
  }

  _updateLiveElements() {
    if (!this.container.querySelector("#hud-facing")) return;
    const tel = this.lastTelemetry || {};
    const state = this.lastState || {};
    const facingEl = this.container.querySelector("#hud-facing");
    const earEl = this.container.querySelector("#hud-ear");
    const perclosEl = this.container.querySelector("#hud-perclos");
    const calEl = this.container.querySelector("#hud-cal-status");
    const chartEl = this.container.querySelector("#hud-ear-chart");

    facingEl.textContent = tel.facing_screen
      ? "Facing screen"
      : state.camera_active
        ? "Not facing screen / Searching face"
        : "Camera Standby (activates T − 180s before prompt)";
    facingEl.className = `hud-facing ${tel.facing_screen ? "" : "not-facing"}`;

    earEl.textContent =
      tel.ear_avg !== null && tel.ear_avg !== undefined
        ? `EAR: ${Number(tel.ear_avg).toFixed(3)}  (L ${Number(tel.ear_left).toFixed(3)}, R ${Number(tel.ear_right).toFixed(3)})`
        : "EAR: —  (waiting for valid frames)";
    perclosEl.textContent =
      tel.perclos_60s !== null && tel.perclos_60s !== undefined
        ? `PERCLOS 60s: ${Number(tel.perclos_60s).toFixed(1)}%  (valid ${Number(tel.valid_sec_60s || 0).toFixed(1)}s) · Blinks: ${tel.blink_rate_60s ?? "—"}/m · Prolonged >=400ms: ${tel.prolonged_closures_60s ?? 0}`
        : `PERCLOS 60s: —  (valid ${Number(tel.valid_sec_60s || 0).toFixed(1)}s)`;
    calEl.textContent = tel.calibrating
      ? `Calibrating baseline… ${Math.round((tel.calibration_progress || 0) * 100)}%`
      : `Baseline EAR: ${Number(tel.ear_baseline || 0.31).toFixed(3)} · Closure thresh: ${Number(tel.closure_threshold || 0.223).toFixed(3)} · Blink dur: ${tel.mean_blink_dur_ms_60s ?? "—"} ms`;

    if (chartEl) {
      chartEl.innerHTML = renderLiveEarTimelineSVG(this.earHistory, tel.closure_threshold);
    }
    this._drawOverlayCanvas();
  }

  _drawOverlayCanvas() {
    const canvas = this.container.querySelector("#hud-overlay-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    ctx.clearRect(0, 0, W, H);

    const state = this.lastState || {};
    const settings = this.lastSettings || {};
    const tel = this.lastTelemetry || state.telemetry || {};

    if (this.stream && this.videoEl && this.videoEl.readyState >= 2) {
      ctx.drawImage(this.videoEl, 0, 0, W, H);
    } else {
      // Stylized dark diagnostic silhouette canvas when in Simulator or Standby mode
      const grad = ctx.createRadialGradient(W * 0.5, H * 0.48, 20, W * 0.5, H * 0.5, W * 0.55);
      grad.addColorStop(0, "#1E2636");
      grad.addColorStop(1, "#0B0E14");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);

      ctx.strokeStyle = "rgba(148,163,184,0.12)";
      ctx.lineWidth = 1;
      for (let x = 40; x < W; x += 40) {
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, H);
        ctx.stroke();
      }
      for (let y = 40; y < H; y += 40) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(W, y);
        ctx.stroke();
      }

      ctx.fillStyle = "#94A3B8";
      ctx.font = "600 13px ui-monospace, monospace";
      ctx.textAlign = "center";
      if (!state.camera_active) {
        ctx.fillText("CAMERA STANDBY — Click 'Start Live Preview' or wait for T − 180s sensing window", W / 2, H - 24);
      } else if (settings.camera_source === "simulator") {
        ctx.fillText("SYNTHETIC PHYSIOLOGY STREAM (No physical camera required)", W / 2, H - 24);
      }
    }

    // Draw Slide 6 style green bounding box + yellow eye/nose/mouth landmark dots
    const ov = tel.overlay;
    if (ov && ov.face_box && state.camera_active) {
      const [bx, by, bw, bh] = ov.face_box;
      ctx.strokeStyle = tel.is_closed ? "#F59E0B" : "#84CC16";
      ctx.lineWidth = 3;
      ctx.strokeRect(bx * W, by * H, bw * W, bh * H);

      const drawDot = (pt, color = "#FDE047", r = 3.5) => {
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(pt[0] * W, pt[1] * H, r, 0, Math.PI * 2);
        ctx.fill();
      };
      (ov.left_eye || []).forEach((pt) => drawDot(pt, tel.is_closed ? "#FB923C" : "#FDE047", 3.4));
      (ov.right_eye || []).forEach((pt) => drawDot(pt, tel.is_closed ? "#FB923C" : "#FDE047", 3.4));
      if (ov.nose) drawDot(ov.nose, "#FACC15", 3.8);
      (ov.mouth || []).forEach((pt) => drawDot(pt, "#FACC15", 3.4));
    }
  }
}
