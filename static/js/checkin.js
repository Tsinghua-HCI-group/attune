/**
 * Cards 02–04 — Evidence-based Micro Check-in Flow (Q1 Attention, Q2 Mental Fatigue VAS, Q3 Difficulty)
 * + Optional Study Sleepiness + Start/End Q2 Anchors + Proposal Slide 12 Reverse Feedback.
 *
 * Psychometric invariants strictly enforced:
 * - NO default selected answer on Q1, Q2, or Q3.
 * - Q2 VAS has NO default midpoint; user must click or drag along the track.
 * - No clinical/diagnostic labels ("normal/abnormal").
 * - Separate storage of Q1, Q2, Q3, and optional Sleepiness (never combined).
 */

import { COPY, ICONS, escapeHtml } from "./i18n.js";

export class CheckinFlowController {
  constructor(container, callbacks) {
    this.container = container;
    this.callbacks = callbacks;
    this.checkin = null;
    this.settings = {};
    this.steps = [];
    this.stepIndex = 0;
    this.startedNotified = false;
    this.stepShownAtPerf = 0;
    this.itemRtMs = { q1: null, q2: null, q3: null };
    this.draft = {};
  }

  load(checkin, settings) {
    this.settings = settings || {};
    if (this.checkin && checkin && this.checkin.checkin_id === checkin.checkin_id) {
      return; // preserve in-progress participant answers on periodic ticks
    }
    this.checkin = checkin;
    this.startedNotified = Boolean(checkin && checkin.answer_started_ms);
    this.draft = {
      attention_raw: null,
      attention_status: checkin ? checkin.attention_status : "not_shown",
      mental_fatigue_vas: null,
      fatigue_status: checkin ? checkin.fatigue_status : "not_shown",
      task_difficulty: null,
      difficulty_status: checkin ? checkin.difficulty_status : "not_shown",
      sleepiness_score: null,
      sleepiness_status: checkin ? checkin.sleepiness_status : "not_shown",
      reverse_feedback_response: null,
    };

    this.steps = [];
    if (checkin) {
      if (checkin.reverse_feedback_guess) {
        this.steps.push("reverse_feedback");
      } else {
        if (checkin.attention_status !== "not_shown") this.steps.push("q1");
        if (checkin.fatigue_status !== "not_shown") this.steps.push("q2");
        if (checkin.difficulty_status !== "not_shown") this.steps.push("q3");
        if (checkin.sleepiness_status !== "not_shown") this.steps.push("sleepiness");
      }
    }
    this.stepIndex = 0;
    this.stepShownAtPerf = performance.now();
    this.itemRtMs = { q1: null, q2: null, q3: null };
    this.render();
  }

  _notifyStarted() {
    if (!this.startedNotified && this.checkin) {
      this.startedNotified = true;
      this.callbacks.onStartAnswering(this.checkin.checkin_id);
    }
  }

  handleKeydown(e) {
    if (!this.checkin || !this.steps.length) return;
    const step = this.steps[this.stepIndex];
    if (step === "q1" && e.key >= "1" && e.key <= "6") {
      this._notifyStarted();
      this.draft.attention_raw = Number(e.key);
      this.draft.attention_status = "answered";
      this.render();
    } else if (step === "q3" && e.key >= "1" && e.key <= "7") {
      this._notifyStarted();
      this.draft.task_difficulty = Number(e.key);
      this.draft.difficulty_status = "answered";
      this.render();
    } else if (e.key === "Enter" && this._canAdvance(step)) {
      this._nextOrSubmit();
    }
  }

  _canAdvance(step) {
    if (step === "q1") {
      return (
        this.draft.attention_raw !== null ||
        this.draft.attention_status === "not_applicable" ||
        this.draft.attention_status === "unsure"
      );
    }
    if (step === "q2") {
      return this.draft.mental_fatigue_vas !== null || this.draft.fatigue_status === "unsure";
    }
    if (step === "q3") {
      return (
        this.draft.task_difficulty !== null ||
        this.draft.difficulty_status === "not_applicable" ||
        this.draft.difficulty_status === "unsure"
      );
    }
    if (step === "sleepiness") {
      return this.draft.sleepiness_score !== null || this.draft.sleepiness_status === "unsure";
    }
    if (step === "reverse_feedback") {
      return this.draft.reverse_feedback_response !== null;
    }
    return true;
  }

  _recordStepRt() {
    const step = this.steps[this.stepIndex];
    if (step in this.itemRtMs && this.stepShownAtPerf > 0) {
      this.itemRtMs[step] = Math.max(0, Math.round(performance.now() - this.stepShownAtPerf));
    }
  }

  _nextOrSubmit() {
    this._recordStepRt();
    if (this.stepIndex < this.steps.length - 1) {
      this.stepIndex += 1;
      this.stepShownAtPerf = performance.now();
      this.render();
    } else {
      this._submitAll("completed");
    }
  }

  _submitAll(status = "completed") {
    if (!this.checkin) return;
    this._recordStepRt();
    const cid = this.checkin.checkin_id;
    const payload = {
      status,
      attention_raw: this.draft.attention_raw,
      attention_status: this.draft.attention_status,
      mental_fatigue_vas: this.draft.mental_fatigue_vas,
      fatigue_status: this.draft.fatigue_status,
      task_difficulty: this.draft.task_difficulty,
      difficulty_status: this.draft.difficulty_status,
      sleepiness_score: this.draft.sleepiness_score,
      sleepiness_status: this.draft.sleepiness_status,
      reverse_feedback_response: this.draft.reverse_feedback_response,
      q1_rt_ms: this.itemRtMs.q1,
      q2_rt_ms: this.itemRtMs.q2,
      q3_rt_ms: this.itemRtMs.q3,
    };
    this.checkin = null;
    this.callbacks.onSubmit(cid, payload);
  }

  render() {
    if (!this.checkin || !this.steps.length) {
      this.container.innerHTML = "";
      return;
    }
    const step = this.steps[this.stepIndex];
    const lang = this.settings.language || "bilingual";

    if (step === "q1") this._renderQ1(lang);
    else if (step === "q2") this._renderQ2(lang);
    else if (step === "q3") this._renderQ3(lang);
    else if (step === "sleepiness") this._renderSleepiness(lang);
    else if (step === "reverse_feedback") this._renderReverseFeedback(lang);
  }

  _renderPromptLines(lang, en, zh, clarEn = "", clarZh = "") {
    let html = "";
    if (lang === "en") {
      html += `<p class="q-prompt-en">${escapeHtml(en)}</p>`;
      if (clarEn) html += `<p class="q-clarifier">${escapeHtml(clarEn)}</p>`;
    } else if (lang === "zh") {
      html += `<p class="q-prompt-en">${escapeHtml(zh)}</p>`;
      if (clarZh) html += `<p class="q-clarifier">${escapeHtml(clarZh)}</p>`;
    } else {
      html += `<p class="q-prompt-en">${escapeHtml(en)}</p>`;
      html += `<p class="q-prompt-zh">${escapeHtml(zh)}</p>`;
      if (clarZh) html += `<p class="q-clarifier">${escapeHtml(clarZh)}</p>`;
    }
    return html;
  }

  _renderFooter(step, lang) {
    const isLast = this.stepIndex === this.steps.length - 1;
    const canNext = this._canAdvance(step);
    const dots = this.steps
      .map(
        (_, i) =>
          `<span class="step-dot ${i === this.stepIndex ? "active" : i < this.stepIndex ? "done" : ""}"></span>`
      )
      .join("");

    const canSnooze = !["start_anchor", "end_anchor"].includes(this.checkin.trigger_type);
    const nextLabel = isLast
      ? lang === "zh"
        ? "完成提交"
        : "Done"
      : lang === "zh"
        ? "下一题 →"
        : "Next →";

    return `
      <div class="checkin-footer">
        <div class="step-dots">${dots}</div>
        <div style="display:flex;align-items:center;gap:6px;">
          ${
            canSnooze
              ? `<button class="btn-subtle" id="chk-btn-snooze" title="Snooze 5 minutes">${lang === "zh" ? "稍后" : "Snooze"}</button>`
              : ""
          }
          <button class="btn-subtle" id="chk-btn-skip">${lang === "zh" ? "跳过" : "Skip"}</button>
          <button class="btn-primary" id="chk-btn-next" ${canNext ? "" : "disabled"}>${nextLabel}</button>
        </div>
      </div>
    `;
  }

  _bindCommonHeaderAndFooter() {
    const closeBtn = this.container.querySelector("#chk-btn-close");
    if (closeBtn) {
      closeBtn.addEventListener("click", () => this._submitAll("skipped"));
    }
    const skipBtn = this.container.querySelector("#chk-btn-skip");
    if (skipBtn) {
      skipBtn.addEventListener("click", () => {
        const step = this.steps[this.stepIndex];
        if (step === "q1") {
          this.draft.attention_raw = null;
          this.draft.attention_status = "skipped";
        } else if (step === "q2") {
          this.draft.mental_fatigue_vas = null;
          this.draft.fatigue_status = "skipped";
        } else if (step === "q3") {
          this.draft.task_difficulty = null;
          this.draft.difficulty_status = "skipped";
        } else if (step === "sleepiness") {
          this.draft.sleepiness_score = null;
          this.draft.sleepiness_status = "skipped";
        }
        if (this.stepIndex < this.steps.length - 1) {
          this.stepIndex += 1;
          this.render();
        } else {
          // If nothing was answered across all steps, mark whole check-in skipped
          const anyAnswered =
            this.draft.attention_raw !== null ||
            this.draft.mental_fatigue_vas !== null ||
            this.draft.task_difficulty !== null ||
            this.draft.attention_status === "not_applicable" ||
            this.draft.attention_status === "unsure" ||
            this.draft.fatigue_status === "unsure";
          this._submitAll(anyAnswered ? "completed" : "skipped");
        }
      });
    }
    const snoozeBtn = this.container.querySelector("#chk-btn-snooze");
    if (snoozeBtn) {
      snoozeBtn.addEventListener("click", () => {
        const cid = this.checkin.checkin_id;
        this.checkin = null;
        this.callbacks.onSnooze(cid);
      });
    }
    const nextBtn = this.container.querySelector("#chk-btn-next");
    if (nextBtn) {
      nextBtn.addEventListener("click", () => this._nextOrSubmit());
    }
  }

  _renderQ1(lang) {
    const c = COPY.q1;
    const tiles = [1, 2, 3, 4, 5, 6]
      .map(
        (n) =>
          `<button type="button" class="scale-tile ${this.draft.attention_raw === n ? "selected" : ""}" data-val="${n}" aria-pressed="${this.draft.attention_raw === n}">${n}</button>`
      )
      .join("");

    this.container.innerHTML = `
      <div class="checkin-top">
        <div class="checkin-pill-group">
          <span class="q-pill"><span class="q-num">Q1</span><span>${lang === "zh" ? c.badgeZh : c.badgeEn}</span></span>
        </div>
        <button class="icon-btn" id="chk-btn-close" title="Skip check-in">${ICONS.close}</button>
      </div>

      ${this._renderPromptLines(lang, c.en, c.zh, c.clarifierEn, c.clarifierZh)}

      <div class="scale-grid cols-6" role="radiogroup" aria-label="Task-related attention 1 to 6">
        ${tiles}
      </div>

      <div class="anchor-row">
        <div class="anchor-side">
          <span class="anchor-icon">${ICONS.target}</span>
          <span class="anchor-label">${lang === "zh" ? c.leftZh : c.leftEn}</span>
          ${lang === "bilingual" ? `<span class="anchor-label-sub">${c.leftZh}</span>` : ""}
        </div>
        <div class="ascending-bars" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span></div>
        <div class="anchor-side right">
          <span class="anchor-icon">${ICONS.offTarget}</span>
          <span class="anchor-label">${lang === "zh" ? c.rightZh : c.rightEn}</span>
          ${lang === "bilingual" ? `<span class="anchor-label-sub">${c.rightZh}</span>` : ""}
        </div>
      </div>

      <div class="secondary-options">
        <button type="button" class="chip-option ${this.draft.attention_status === "not_applicable" ? "selected" : ""}" data-special="not_applicable">
          ${lang === "zh" ? c.naZh : lang === "en" ? c.naEn : `${c.naEn} · ${c.naZh}`}
        </button>
        <button type="button" class="chip-option ${this.draft.attention_status === "unsure" ? "selected" : ""}" data-special="unsure">
          ${lang === "zh" ? c.unsureZh : lang === "en" ? c.unsureEn : `${c.unsureEn} · ${c.unsureZh}`}
        </button>
      </div>

      ${this._renderFooter("q1", lang)}
    `;

    this.container.querySelectorAll(".scale-tile").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._notifyStarted();
        this.draft.attention_raw = Number(btn.dataset.val);
        this.draft.attention_status = "answered";
        this.render();
      });
    });

    this.container.querySelectorAll(".chip-option").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._notifyStarted();
        this.draft.attention_raw = null;
        this.draft.attention_status = btn.dataset.special;
        this.render();
      });
    });

    this._bindCommonHeaderAndFooter();
  }

  _renderQ2(lang) {
    const c = COPY.q2;
    const isNow = this.checkin.fatigue_frame === "right_now";
    const isStart = this.checkin.trigger_type === "start_anchor";
    const isEnd = this.checkin.trigger_type === "end_anchor";

    const badge = isStart
      ? lang === "zh"
        ? c.anchorStartZh
        : c.anchorStartEn
      : isEnd
        ? lang === "zh"
          ? c.anchorEndZh
          : c.anchorEndEn
        : lang === "zh"
          ? c.badgeZh
          : c.badgeEn;

    const val = this.draft.mental_fatigue_vas;
    const hasVal = val !== null && val !== undefined;
    const showBadge = this.settings.show_vas_numeric_badge !== false;

    this.container.innerHTML = `
      <div class="checkin-top">
        <div class="checkin-pill-group">
          <span class="q-pill"><span class="q-num">Q2</span><span>${escapeHtml(badge)}</span></span>
        </div>
        <button class="icon-btn" id="chk-btn-close" title="Skip check-in">${ICONS.close}</button>
      </div>

      ${this._renderPromptLines(
        lang,
        isNow ? c.nowEn : c.preEn,
        isNow ? c.nowZh : c.preZh,
        c.clarifierEn,
        c.clarifierZh
      )}

      <div class="vas-container">
        <div class="vas-badge-track">
          <div class="vas-value-badge ${hasVal && showBadge ? "" : "hidden"}" id="vas-badge" style="left:${hasVal ? val : 50}%">
            ${hasVal ? Math.round(val) : ""}
          </div>
        </div>
        <div class="vas-ends">
          <span>0</span>
          <span>100</span>
        </div>
        <div class="vas-track-interactive" id="vas-track" role="slider" tabindex="0"
             aria-label="Mental fatigue 0 to 100" aria-valuemin="0" aria-valuemax="100"
             aria-valuenow="${hasVal ? Math.round(val) : ""}">
          <div class="vas-track-rail">
            <div class="vas-track-fill" id="vas-fill" style="width:${hasVal ? val : 0}%"></div>
          </div>
          <div class="vas-thumb ${hasVal ? "" : "unselected"}" id="vas-thumb" style="left:${hasVal ? val : 0}%"></div>
        </div>
        <div class="vas-tap-hint" id="vas-hint">
          ${hasVal ? (lang === "zh" ? "已选择，可继续拖动微调" : "Selected — drag to adjust if needed") : lang === "zh" ? c.tapZh : c.tapEn}
        </div>
      </div>

      <div class="anchor-row">
        <div class="anchor-side">
          <span class="anchor-icon">${ICONS.batteryFull}</span>
          <span class="anchor-label">${lang === "zh" ? c.leftZh : c.leftEn}</span>
          ${lang === "bilingual" ? `<span class="anchor-label-sub">${c.leftZh}</span>` : ""}
        </div>
        <div class="anchor-side right">
          <span class="anchor-icon">${ICONS.batteryEmpty}</span>
          <span class="anchor-label">${lang === "zh" ? c.rightZh : c.rightEn}</span>
          ${lang === "bilingual" ? `<span class="anchor-label-sub">${c.rightZh}</span>` : ""}
        </div>
      </div>

      <div class="secondary-options">
        <button type="button" class="chip-option ${this.draft.fatigue_status === "unsure" ? "selected" : ""}" id="q2-unsure">
          ${lang === "zh" ? c.unsureZh : lang === "en" ? c.unsureEn : `${c.unsureEn} · ${c.unsureZh}`}
        </button>
      </div>

      ${this._renderFooter("q2", lang)}
    `;

    const track = this.container.querySelector("#vas-track");
    const fill = this.container.querySelector("#vas-fill");
    const thumb = this.container.querySelector("#vas-thumb");
    const badgeEl = this.container.querySelector("#vas-badge");
    const hintEl = this.container.querySelector("#vas-hint");
    const nextBtn = this.container.querySelector("#chk-btn-next");
    const unsureBtn = this.container.querySelector("#q2-unsure");

    const updateFromClientX = (clientX) => {
      const rect = track.getBoundingClientRect();
      if (rect.width <= 0) return;
      const pct = Math.max(0, Math.min(100, ((clientX - rect.left) / rect.width) * 100));
      const rounded = Math.round(pct);
      this._notifyStarted();
      this.draft.mental_fatigue_vas = rounded;
      this.draft.fatigue_status = "answered";
      fill.style.width = `${rounded}%`;
      thumb.style.left = `${rounded}%`;
      thumb.classList.remove("unselected");
      track.setAttribute("aria-valuenow", String(rounded));
      if (showBadge) {
        badgeEl.textContent = String(rounded);
        badgeEl.style.left = `${Math.max(8, Math.min(92, rounded))}%`;
        badgeEl.classList.remove("hidden");
      }
      hintEl.textContent = lang === "zh" ? "已选择，可继续拖动微调" : "Selected — drag to adjust if needed";
      unsureBtn.classList.remove("selected");
      if (nextBtn) nextBtn.disabled = false;
    };

    let dragging = false;
    track.addEventListener("pointerdown", (e) => {
      dragging = true;
      track.setPointerCapture(e.pointerId);
      updateFromClientX(e.clientX);
    });
    track.addEventListener("pointermove", (e) => {
      if (dragging) updateFromClientX(e.clientX);
    });
    track.addEventListener("pointerup", () => {
      dragging = false;
    });
    track.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        const cur = this.draft.mental_fatigue_vas ?? 50;
        const next = Math.max(0, Math.min(100, cur + (e.key === "ArrowRight" ? 5 : -5)));
        this._notifyStarted();
        this.draft.mental_fatigue_vas = next;
        this.draft.fatigue_status = "answered";
        this.render();
      }
    });

    unsureBtn.addEventListener("click", () => {
      this._notifyStarted();
      this.draft.mental_fatigue_vas = null;
      this.draft.fatigue_status = "unsure";
      this.render();
    });

    this._bindCommonHeaderAndFooter();
  }

  _renderQ3(lang) {
    const c = COPY.q3;
    const tiles = [1, 2, 3, 4, 5, 6, 7]
      .map(
        (n) =>
          `<button type="button" class="scale-tile ${this.draft.task_difficulty === n ? "selected" : ""}" data-val="${n}" aria-pressed="${this.draft.task_difficulty === n}">${n}</button>`
      )
      .join("");

    this.container.innerHTML = `
      <div class="checkin-top">
        <div class="checkin-pill-group">
          <span class="q-pill"><span class="q-num">Q3</span><span>${lang === "zh" ? c.badgeZh : c.badgeEn}</span></span>
          <span class="occasional-pill">${lang === "zh" ? c.tagZh : c.tagEn}</span>
        </div>
        <button class="icon-btn" id="chk-btn-close" title="Skip check-in">${ICONS.close}</button>
      </div>

      ${this._renderPromptLines(lang, c.en, c.zh)}

      <div class="scale-grid cols-7" role="radiogroup" aria-label="Perceived task difficulty 1 to 7">
        ${tiles}
      </div>

      <div class="anchor-row">
        <div class="anchor-side">
          <span class="anchor-icon">${ICONS.bars}</span>
          <span class="anchor-label">${lang === "zh" ? c.leftZh : c.leftEn}</span>
          ${lang === "bilingual" ? `<span class="anchor-label-sub">${c.leftZh}</span>` : ""}
        </div>
        <div class="ascending-bars" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span></div>
        <div class="anchor-side right">
          <span class="anchor-icon">${ICONS.mountain}</span>
          <span class="anchor-label">${lang === "zh" ? c.rightZh : c.rightEn}</span>
          ${lang === "bilingual" ? `<span class="anchor-label-sub">${c.rightZh}</span>` : ""}
        </div>
      </div>

      <div class="secondary-options">
        <button type="button" class="chip-option ${this.draft.difficulty_status === "not_applicable" ? "selected" : ""}" data-special="not_applicable">
          ${lang === "zh" ? c.naZh : lang === "en" ? c.naEn : `${c.naEn} · ${c.naZh}`}
        </button>
        <button type="button" class="chip-option ${this.draft.difficulty_status === "unsure" ? "selected" : ""}" data-special="unsure">
          ${lang === "zh" ? c.unsureZh : lang === "en" ? c.unsureEn : `${c.unsureEn} · ${c.unsureZh}`}
        </button>
      </div>

      ${this._renderFooter("q3", lang)}
    `;

    this.container.querySelectorAll(".scale-tile").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._notifyStarted();
        this.draft.task_difficulty = Number(btn.dataset.val);
        this.draft.difficulty_status = "answered";
        this.render();
      });
    });

    this.container.querySelectorAll(".chip-option").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._notifyStarted();
        this.draft.task_difficulty = null;
        this.draft.difficulty_status = btn.dataset.special;
        this.render();
      });
    });

    this._bindCommonHeaderAndFooter();
  }

  _renderSleepiness(lang) {
    const c = COPY.sleepiness;
    const tiles = [1, 2, 3, 4, 5, 6, 7, 8, 9]
      .map(
        (n) =>
          `<button type="button" class="scale-tile ${this.draft.sleepiness_score === n ? "selected" : ""}" data-val="${n}">${n}</button>`
      )
      .join("");

    this.container.innerHTML = `
      <div class="checkin-top">
        <div class="checkin-pill-group">
          <span class="q-pill"><span class="q-num">S</span><span>${lang === "zh" ? c.badgeZh : c.badgeEn}</span></span>
        </div>
        <button class="icon-btn" id="chk-btn-close">${ICONS.close}</button>
      </div>
      ${this._renderPromptLines(lang, c.en, c.zh, c.clarifierEn, c.clarifierZh)}
      <div class="scale-grid cols-9">${tiles}</div>
      <div class="anchor-row">
        <span class="anchor-label">${c.leftEn}</span>
        <span class="anchor-label">${c.rightEn}</span>
      </div>
      <div class="secondary-options">
        <button type="button" class="chip-option ${this.draft.sleepiness_status === "unsure" ? "selected" : ""}" id="slp-unsure">Unsure · 不确定</button>
      </div>
      ${this._renderFooter("sleepiness", lang)}
    `;

    this.container.querySelectorAll(".scale-tile").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._notifyStarted();
        this.draft.sleepiness_score = Number(btn.dataset.val);
        this.draft.sleepiness_status = "answered";
        this.render();
      });
    });
    this.container.querySelector("#slp-unsure").addEventListener("click", () => {
      this._notifyStarted();
      this.draft.sleepiness_score = null;
      this.draft.sleepiness_status = "unsure";
      this.render();
    });
    this._bindCommonHeaderAndFooter();
  }

  _renderReverseFeedback(lang) {
    const guess = this.checkin.reverse_feedback_guess || "";
    this.container.innerHTML = `
      <div class="checkin-top">
        <div class="checkin-pill-group">
          <span class="q-pill"><span class="q-num">AI</span><span>${lang === "zh" ? "反向状态确认" : "Reverse Feedback"}</span></span>
          <span class="occasional-pill">Experimental</span>
        </div>
        <button class="icon-btn" id="chk-btn-close">${ICONS.close}</button>
      </div>

      <div class="rf-guess-box">${escapeHtml(guess)}</div>

      <div class="rf-btn-stack">
        <button type="button" class="rf-choice" data-rf="confirmed_tired">
          ✓ ${lang === "zh" ? "是的，确实有点注意力下降 / 累了" : "Yes, that's true (getting distracted / tired)"}
        </button>
        <button type="button" class="rf-choice" data-rf="contradicted_focused">
          ✕ ${lang === "zh" ? "没有，我现在其实非常专注！" : "No, I'm actually focused!"}
        </button>
        <button type="button" class="rf-choice" data-rf="not_sure">
          ? ${lang === "zh" ? "不确定" : "Not sure"}
        </button>
      </div>
    `;

    this.container.querySelectorAll(".rf-choice").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._notifyStarted();
        this.draft.reverse_feedback_response = btn.dataset.rf;
        this._submitAll("completed");
      });
    });
    this._bindCommonHeaderAndFooter();
  }
}
