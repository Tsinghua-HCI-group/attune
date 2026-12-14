/**
 * Daily 3-Minute Brief Psychomotor Vigilance Task (PVT-B, Basner et al., 2011).
 * Standard parameters: 180s duration (plus 30s demo mode), random 1-4s ISI,
 * Lapse >= 355 ms, False Start < 100 ms or premature press.
 */

import { escapeHtml } from "./i18n.js";

export class PvtController {
  constructor(container, callbacks) {
    this.container = container;
    this.callbacks = callbacks;
    this.running = false;
    this.mode = "standard_3m";
    this.durationSec = 180;
    this.phase = "idle"; // idle | waiting_isi | stimulus | feedback | done
    this.startedAtIso = null;
    this.startPerf = 0;
    this.stimPerf = 0;
    this.currentIsiMs = 0;
    this.trials = [];
    this.isiTimer = null;
    this.rafId = null;
    this.feedbackTimer = null;
    this.history = [];
    this.lastSummary = null;
  }

  setHistory(runs) {
    this.history = runs || [];
    if (!this.running) this.render();
  }

  setLastSummary(run) {
    this.lastSummary = run;
    if (!this.running) this.render();
  }

  start(mode = "standard_3m") {
    this.stop(false);
    this.mode = mode;
    this.durationSec = mode === "demo_30s" ? 30 : 180;
    this.running = true;
    this.startedAtIso = new Date().toISOString();
    this.startPerf = performance.now();
    this.trials = [];
    this.lastSummary = null;
    this.render();
    this._scheduleNextStimulus();
    this._loopFrame();
  }

  stop(saveIfTrials = false) {
    this.running = false;
    clearTimeout(this.isiTimer);
    clearTimeout(this.feedbackTimer);
    cancelAnimationFrame(this.rafId);
    this.isiTimer = null;
    this.feedbackTimer = null;
    this.rafId = null;
    if (saveIfTrials && this.trials.length > 0) {
      const elapsedSec = Math.max(1, (performance.now() - this.startPerf) / 1000);
      this.callbacks.onComplete({
        mode: this.mode,
        started_at: this.startedAtIso,
        ended_at: new Date().toISOString(),
        duration_sec: Math.round(elapsedSec * 10) / 10,
        trials: this.trials,
      });
    }
    this.phase = saveIfTrials ? "done" : "idle";
    this.render();
  }

  _scheduleNextStimulus() {
    if (!this.running) return;
    const elapsedSec = (performance.now() - this.startPerf) / 1000;
    if (elapsedSec >= this.durationSec) {
      this.stop(true);
      return;
    }
    this.phase = "waiting_isi";
    this._updateArena("+", "waiting");
    // Standard Basner et al. PVT-B ISI: 1000–4000 ms
    const isi = Math.floor(1000 + Math.random() * 3000);
    this.currentIsiMs = isi;
    this.isiTimer = setTimeout(() => {
      if (!this.running) return;
      const nowElapsed = (performance.now() - this.startPerf) / 1000;
      if (nowElapsed >= this.durationSec) {
        this.stop(true);
        return;
      }
      this.phase = "stimulus";
      this.stimPerf = performance.now();
    }, isi);
  }

  _loopFrame() {
    if (!this.running) return;
    const now = performance.now();
    const elapsedSec = (now - this.startPerf) / 1000;
    const remSec = Math.max(0, this.durationSec - elapsedSec);

    const remEl = this.container.querySelector("#pvt-rem-time");
    if (remEl) {
      const m = Math.floor(remSec / 60);
      const s = Math.floor(remSec % 60);
      remEl.textContent = `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    }
    const countEl = this.container.querySelector("#pvt-trial-count");
    if (countEl) {
      countEl.textContent = `Trials: ${this.trials.length}`;
    }

    if (elapsedSec >= this.durationSec && this.phase !== "stimulus") {
      this.stop(true);
      return;
    }

    if (this.phase === "stimulus") {
      const rt = Math.round(now - this.stimPerf);
      this._updateArena(String(rt), "");
      // Timeout a single unattended stimulus after 5000 ms
      if (rt >= 5000) {
        this.trials.push({
          trial: this.trials.length + 1,
          isi_ms: this.currentIsiMs,
          rt_ms: 5000,
          status: "valid",
        });
        this._showFeedback("5000 ms (Lapse)", "false-start");
      }
    }
    this.rafId = requestAnimationFrame(() => this._loopFrame());
  }

  handleResponse() {
    if (!this.running) return;
    if (this.phase === "waiting_isi") {
      clearTimeout(this.isiTimer);
      this.trials.push({
        trial: this.trials.length + 1,
        isi_ms: this.currentIsiMs,
        rt_ms: 0,
        status: "false_start",
      });
      this._showFeedback("FALSE START", "false-start");
    } else if (this.phase === "stimulus") {
      const rt = Math.round(performance.now() - this.stimPerf);
      if (rt < 100) {
        this.trials.push({
          trial: this.trials.length + 1,
          isi_ms: this.currentIsiMs,
          rt_ms: rt,
          status: "false_start",
        });
        this._showFeedback(`${rt} ms · TOO EARLY`, "false-start");
      } else {
        this.trials.push({
          trial: this.trials.length + 1,
          isi_ms: this.currentIsiMs,
          rt_ms: rt,
          status: "valid",
        });
        const label = rt >= 355 ? `${rt} ms · Lapse` : `${rt} ms`;
        this._showFeedback(label, rt >= 355 ? "false-start" : "feedback");
      }
    }
  }

  _showFeedback(text, cls) {
    this.phase = "feedback";
    this._updateArena(text, cls);
    this.feedbackTimer = setTimeout(() => {
      this._scheduleNextStimulus();
    }, 650);
  }

  _updateArena(text, cls) {
    const el = this.container.querySelector("#pvt-counter");
    if (!el) return;
    el.textContent = text;
    el.className = `pvt-counter ${cls || ""}`;
  }

  handleKeydown(e) {
    if (this.running && (e.code === "Space" || e.key === " ")) {
      e.preventDefault();
      this.handleResponse();
    }
  }

  render() {
    const rows = (this.history || [])
      .slice(0, 12)
      .map(
        (r) => `
          <tr>
            <td>${escapeHtml((r.started_at || "").slice(0, 16).replace("T", " "))}</td>
            <td>${escapeHtml(r.mode === "demo_30s" ? "30s Demo" : "3-min PVT-B")}</td>
            <td>${r.valid_trials}/${r.trial_count}</td>
            <td><strong>${r.median_rt_ms ?? "—"} ms</strong></td>
            <td>${r.mean_inv_rt ?? "—"}</td>
            <td>${r.lapses_355ms}</td>
            <td>${r.false_starts}</td>
          </tr>
        `
      )
      .join("");

    const summaryBanner = this.lastSummary
      ? `
        <div class="stat-grid" style="margin-top:14px;" id="pvt-last-summary">
          <div class="stat-card">
            <div class="stat-label">Last Run Median RT</div>
            <div class="stat-val">${this.lastSummary.median_rt_ms ?? "—"} ms</div>
            <div class="stat-sub">Valid: ${this.lastSummary.valid_trials}/${this.lastSummary.trial_count}</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Reciprocal Speed (1/RT)</div>
            <div class="stat-val">${this.lastSummary.mean_inv_rt ?? "—"}</div>
            <div class="stat-sub">s<sup>-1</sup> (higher = faster)</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Lapses (&ge; 355 ms)</div>
            <div class="stat-val" style="color:${this.lastSummary.lapses_355ms > 0 ? "var(--status-amber)" : "var(--status-green)"}">${this.lastSummary.lapses_355ms}</div>
            <div class="stat-sub">Fastest 10%: ${this.lastSummary.fastest_10pct_rt_ms ?? "—"} ms</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">False Starts (&lt; 100 ms)</div>
            <div class="stat-val">${this.lastSummary.false_starts}</div>
            <div class="stat-sub">Slowest 10%: ${this.lastSummary.slowest_10pct_rt_ms ?? "—"} ms</div>
          </div>
        </div>
      `
      : "";

    this.container.innerHTML = `
      <div class="panel-card">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">Daily 3-Minute Brief Psychomotor Vigilance Task (PVT-B)</h2>
            <p class="panel-subtitle">
              Behavioral vigilance reference (Basner et al., 2011 · ISI 1–4 s · Lapse ≥ 355 ms · False start &lt; 100 ms). Press <strong>Spacebar</strong> or click the dark arena the instant the red counter appears.
            </p>
          </div>
          <div style="display:flex;gap:8px;">
            ${
              this.running
                ? `<button class="ghost-btn" id="pvt-btn-abort">Abort</button>`
                : `
                  <button class="ghost-btn" id="pvt-btn-demo">Quick Demo (30s)</button>
                  <button class="btn-primary" id="pvt-btn-start">Start 3-Min PVT-B</button>
                `
            }
          </div>
        </div>

        <div class="pvt-arena" id="pvt-arena" tabindex="0">
          <div class="pvt-hud-bar">
            <span id="pvt-rem-time">${this.running ? `${Math.floor(this.durationSec / 60)}:00` : "READY"}</span>
            <span id="pvt-trial-count">Trials: ${this.trials.length}</span>
          </div>
          <div class="pvt-counter ${this.running ? "waiting" : "waiting"}" id="pvt-counter">
            ${this.running ? "+" : "Click 'Start 3-Min PVT-B' (or 30s Demo) to begin"}
          </div>
          <div style="margin-top:14px;font-size:12px;color:#94A3B8;">
            ${this.running ? "Tap anywhere here or press SPACE as soon as the red millisecond counter starts" : "One daily PVT-B provides an objective vigilance reference — not a standalone cognitive fatigue ground truth."}
          </div>
        </div>
        ${summaryBanner}
      </div>

      <div class="panel-card">
        <div class="panel-header">
          <div>
            <h3 class="panel-title">Recorded PVT-B History</h3>
            <p class="panel-subtitle">Median RT, reciprocal speed (1/RT, s<sup>-1</sup>), lapses (&ge; 355 ms), and false starts.</p>
          </div>
        </div>
        <div class="data-table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Timestamp (UTC)</th>
                <th>Protocol</th>
                <th>Valid Trials</th>
                <th>Median RT</th>
                <th>Mean 1/RT</th>
                <th>Lapses (≥355ms)</th>
                <th>False Starts</th>
              </tr>
            </thead>
            <tbody>
              ${rows || `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:18px;">No PVT-B runs recorded yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;

    const arena = this.container.querySelector("#pvt-arena");
    arena.addEventListener("pointerdown", () => {
      if (this.running) this.handleResponse();
    });

    const startBtn = this.container.querySelector("#pvt-btn-start");
    if (startBtn) startBtn.addEventListener("click", () => this.start("standard_3m"));

    const demoBtn = this.container.querySelector("#pvt-btn-demo");
    if (demoBtn) demoBtn.addEventListener("click", () => this.start("demo_30s"));

    const abortBtn = this.container.querySelector("#pvt-btn-abort");
    if (abortBtn) abortBtn.addEventListener("click", () => this.stop(false));
  }
}
