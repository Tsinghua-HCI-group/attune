/**
 * Full Study Workspace Panels:
 * - Tab 1: Personal Fatigue Profile & Personal Fatigue Timetable (PPTX Slides 10 & 13)
 * - Tab 4: Pilot Study Feasibility, 6-Participant Cohort Grid, Event Log & Research Data Export
 */

import { renderFatigueProfileScatterSVG } from "./charts.js";
import { escapeHtml } from "./i18n.js";

let profileMetric = "fatigue";

export function renderTimetablePanel(container, ctx) {
  const { profile, settings, activities, callbacks } = ctx;
  const lang = settings.language || "bilingual";

  if (!profile) {
    container.innerHTML = `<div class="panel-card"><p>Loading personal profile…</p></div>`;
    return;
  }

  const bandCards = (profile.timetable || [])
    .map((b) => {
      const covLabel =
        b.coverage === "emerging"
          ? lang === "zh"
            ? "趋势显现"
            : "Emerging"
          : b.coverage === "preliminary"
            ? lang === "zh"
              ? "初步参考"
              : "Preliminary"
            : lang === "zh"
              ? "数据不足"
              : "Insufficient data";
      const valStr = b.fatigue_mean !== null ? `${b.fatigue_mean} / 100` : "—";
      const spreadStr =
        b.n_obs >= 2 ? `IQR ${b.fatigue_iqr} · n=${b.n_obs} (${b.n_sessions} sessions)` : `n=${b.n_obs} obs`;
      const sug = lang === "zh" ? b.suggestion_zh : b.suggestion_en;

      return `
        <div class="band-card ${escapeHtml(b.suggestion_key)}">
          <div class="band-top">
            <span class="band-time">${escapeHtml(b.band)}</span>
            <span class="coverage-tag ${escapeHtml(b.coverage)}">${escapeHtml(covLabel)}</span>
          </div>
          <div class="band-metric">${valStr}</div>
          <div class="band-meta">${escapeHtml(spreadStr)}${b.perclos_mean !== null ? ` · PERCLOS ${b.perclos_mean}%` : ""}</div>
          <div class="band-suggestion">${escapeHtml(sug)}</div>
        </div>
      `;
    })
    .join("");

  const legendItems = (activities || [])
    .map(
      (a) =>
        `<span class="legend-item"><span class="legend-dot" style="background:${a.color}"></span>${escapeHtml(lang === "zh" ? a.zh : a.en)}</span>`
    )
    .join("");

  const assocRows = Object.entries(profile.associations || {})
    .map(([key, val]) => {
      const names = {
        elapsed_min_vs_fatigue: "Elapsed Work Time (min) ↔ Mental Fatigue (0–100)",
        perclos_60s_vs_fatigue: "Pre-Prompt PERCLOS (60s) ↔ Mental Fatigue (0–100)",
        ear_120s_vs_fatigue: "Pre-Prompt EAR (120s) ↔ Mental Fatigue (0–100)",
        perclos_60s_vs_attention_raw: "Pre-Prompt PERCLOS (60s) ↔ Off-Task Attention (Q1 raw 1–6)",
        difficulty_vs_fatigue: "Perceived Task Difficulty (Q3 1–7) ↔ Mental Fatigue (0–100)",
        perclos_60s_vs_sleepiness: "Pre-Prompt PERCLOS (60s) ↔ Sleepiness (Separate Study Item)",
      };
      return `
        <tr>
          <td>${escapeHtml(names[key] || key)}</td>
          <td>${val.n}</td>
          <td><strong>${val.spearman_r !== null ? val.spearman_r : "—"}</strong></td>
          <td>${val.pearson_r !== null ? val.pearson_r : "—"}</td>
          <td><span class="coverage-tag">${escapeHtml(val.note)}</span></td>
        </tr>
      `;
    })
    .join("");

  const loso = profile.loso_evaluation || {};
  const losoBlock =
    loso.status === "exploratory_loso_cv"
      ? `
        <div class="stat-grid" style="margin-top:14px;">
          <div class="stat-card">
            <div class="stat-label">LOSO Folds</div>
            <div class="stat-val">${loso.n_sessions_cv}</div>
            <div class="stat-sub">${loso.n_obs_cv} eye-aligned obs</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Baseline MAE (Time+Act)</div>
            <div class="stat-val">${loso.baseline_mae}</div>
            <div class="stat-sub">0–100 VAS scale</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Multimodal MAE (+Eye)</div>
            <div class="stat-val">${loso.multimodal_mae}</div>
            <div class="stat-sub">EAR + PERCLOS + Blinks</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Delta MAE (Multi − Base)</div>
            <div class="stat-val" style="color:${loso.mae_delta < 0 ? "var(--status-green)" : "var(--ink-primary)"}">${loso.mae_delta > 0 ? `+${loso.mae_delta}` : loso.mae_delta}</div>
            <div class="stat-sub">${loso.mae_delta < 0 ? "Eye signals reduced error" : "No error reduction yet"}</div>
          </div>
        </div>
        <div style="font-size:11.5px;color:var(--ink-muted);margin-top:8px;">${escapeHtml(loso.note || "")}</div>
      `
      : `<div style="font-size:12px;color:var(--ink-muted);margin-top:12px;">LOSO Cross-Validation: ${escapeHtml(loso.note || "Collect >= 3 sessions with eye features to run held-out session comparison.")}</div>`;

  const sessionRows = (profile.recent_sessions || [])
    .slice(0, 8)
    .map((s) => {
      const anchorStr =
        s.start_fatigue_anchor !== null && s.end_fatigue_anchor !== null
          ? `${s.start_fatigue_anchor} → ${s.end_fatigue_anchor} (${s.fatigue_delta >= 0 ? `+${s.fatigue_delta}` : s.fatigue_delta})`
          : s.start_fatigue_anchor !== null
            ? `Start ${s.start_fatigue_anchor}`
            : "—";
      return `
        <tr>
          <td>${escapeHtml((s.started_at || "").slice(0, 16).replace("T", " "))}</td>
          <td>${escapeHtml(s.activity)}</td>
          <td>${s.active_min}m <span style="color:var(--ink-muted)">/ ${s.paused_min}m</span></td>
          <td>${s.breaks_count}</td>
          <td>${s.checkins_completed}</td>
          <td>${escapeHtml(anchorStr)}</td>
          <td>
            <input type="text" class="session-note-input" data-sid="${escapeHtml(s.session_id)}"
                   value="${escapeHtml(s.notes || "")}" placeholder="Add reflection..."
                   style="border:1px solid var(--border-hairline);border-radius:7px;padding:4px 7px;font-size:11.5px;width:140px;"/>
          </td>
        </tr>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">${lang === "zh" ? "个人疲劳画像" : "Personal Fatigue Profile"} · ${escapeHtml(profile.participant_id)}</h2>
          <p class="panel-subtitle">
            ${
              lang === "zh"
                ? "按已工作时长（0–120 分钟）对齐观测点；浅蓝底纹对应预实验三个随机采样窗口（0–25、50–75、95–120 分钟）。"
                : "Observations aligned by elapsed work time (0–120 min). Shaded bands indicate the 3 pilot sampling windows (0–25, 50–75, 95–120 min)."
            }
          </p>
        </div>
        <div class="seg-mini" id="prof-metric-switch">
          <button type="button" class="${profileMetric === "fatigue" ? "active" : ""}" data-pm="fatigue">${lang === "zh" ? "脑力疲劳 (0–100)" : "Mental Fatigue (0–100)"}</button>
          <button type="button" class="${profileMetric === "focus" ? "active" : ""}" data-pm="focus">${lang === "zh" ? "专注分 (7 − Q1)" : "Focus (7 − Q1)"}</button>
          <button type="button" class="${profileMetric === "perclos" ? "active" : ""}" data-pm="perclos">PERCLOS 60s (%)</button>
        </div>
      </div>

      ${renderFatigueProfileScatterSVG(profile.observations, profileMetric, false)}

      <div class="legend-row">
        ${legendItems}
        <span class="legend-item"><span class="legend-ring"></span>${lang === "zh" ? "自主触发 Self-initiated" : "Self-initiated"}</span>
      </div>
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">${lang === "zh" ? "个人疲劳时间表（观察 → 学习 → 规划）" : "Personal Fatigue Timetable (Observe → Learn → Plan)"}</h2>
          <p class="panel-subtitle">
            ${
              lang === "zh"
                ? "基于你的多次工作时段数据提供规划参考，而非一刀切的番茄钟或强制打断提醒。"
                : "Planning support based on your repeated sessions — never a universal Pomodoro or compulsory reminder."
            }
          </p>
        </div>
        ${
          profile.observations.length === 0
            ? `<button class="btn-primary" id="tt-btn-seed">Load 6-Day Pilot Demo Data</button>`
            : ""
        }
      </div>

      <div class="timetable-grid">${bandCards}</div>

      <div class="disclaimer-banner" style="margin-top:14px;">
        <strong>Scientific Note:</strong> ${escapeHtml(lang === "zh" ? profile.disclaimer.zh : profile.disclaimer.en)}
        Q1 (Attention), Q2 (Mental Fatigue VAS), and Q3 (Perceived Difficulty) are stored and analyzed separately without composite scoring.
      </div>
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h3 class="panel-title">Within-Person Exploratory Multimodal Associations</h3>
          <p class="panel-subtitle">RQ1: Compare pre-prompt EAR &amp; PERCLOS against subjective fatigue, attention, and sleepiness separately.</p>
        </div>
      </div>
      <div class="data-table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Construct Pair</th>
              <th>n</th>
              <th>Spearman ρ</th>
              <th>Pearson r</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>${assocRows}</tbody>
        </table>
      </div>
      ${losoBlock}
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h3 class="panel-title">Recent Work Sessions &amp; Anchor Deltas</h3>
          <p class="panel-subtitle">Session duration (active / paused), breaks taken, start-to-end fatigue change, and optional reflection notes.</p>
        </div>
      </div>
      <div class="data-table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Started (UTC)</th>
              <th>Activity</th>
              <th>Active / Paused</th>
              <th>Breaks</th>
              <th>Check-ins</th>
              <th>Fatigue Anchor</th>
              <th>Session Note</th>
            </tr>
          </thead>
          <tbody>
            ${sessionRows || `<tr><td colspan="7" style="text-align:center;color:var(--ink-muted);padding:16px;">No sessions recorded yet.</td></tr>`}
          </tbody>
        </table>
      </div>
    </div>
  `;

  container.querySelectorAll(".session-note-input").forEach((inp) => {
    inp.addEventListener("change", () => {
      if (callbacks.onSaveSessionNote) {
        callbacks.onSaveSessionNote(inp.dataset.sid, inp.value);
      }
    });
  });

  container.querySelectorAll("#prof-metric-switch button").forEach((btn) => {
    btn.addEventListener("click", () => {
      profileMetric = btn.dataset.pm;
      renderTimetablePanel(container, ctx);
    });
  });

  const seedBtn = container.querySelector("#tt-btn-seed");
  if (seedBtn) {
    seedBtn.addEventListener("click", () => callbacks.onSeedDemo());
  }
}

export function renderStudyPanel(container, ctx) {
  const { profile, studyOverview, pilotReadiness, recentCheckins, recentContextEvents, settings, callbacks } = ctx;
  const f = (profile && profile.feasibility) || {};
  const lang = settings.language || "bilingual";

  const cohortCards = ((studyOverview && studyOverview.cohort) || [])
    .map(
      (c) => `
        <div class="cohort-mini-card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <strong>${escapeHtml(c.participant_id)}</strong>
            <span class="coverage-tag">${escapeHtml(c.chronotype)} · ${c.feasibility.sessions_recorded}d</span>
          </div>
          ${renderFatigueProfileScatterSVG(c.observations, "fatigue", true)}
          <div style="font-size:11px;color:var(--ink-muted);display:flex;justify-content:space-between;margin-top:4px;">
            <span>Usable: ${c.feasibility.usable_multimodal_obs}/${c.feasibility.scheduled_prompts}</span>
            <span>Cam valid: ${c.feasibility.mean_camera_valid_ratio_pct ?? "—"}%</span>
          </div>
        </div>
      `
    )
    .join("");

  const checkinRows = (recentCheckins || [])
    .slice(-20)
    .reverse()
    .map((c) => {
      const q1Str =
        c.attention_raw !== null && c.attention_raw !== undefined
          ? `${c.attention_raw} (F=${7 - c.attention_raw})`
          : c.attention_status;
      const q2Str =
        c.mental_fatigue_vas !== null && c.mental_fatigue_vas !== undefined
          ? `${c.mental_fatigue_vas}`
          : c.fatigue_status;
      const q3Str =
        c.task_difficulty !== null && c.task_difficulty !== undefined
          ? `${c.task_difficulty}`
          : c.difficulty_status;
      const eyeStr =
        c.pre_perclos_60s !== null && c.pre_perclos_60s !== undefined
          ? `EAR ${c.pre_ear_120s_mean ?? "—"} / P ${c.pre_perclos_60s}%`
          : c.eye_quality_flag || "—";

      return `
        <tr>
          <td>${escapeHtml((c.prompt_at || "").slice(11, 19))}</td>
          <td><span class="coverage-tag">${escapeHtml(c.trigger_type)}</span></td>
          <td>${Math.round((c.elapsed_work_sec || 0) / 60)}m</td>
          <td>${escapeHtml(c.status)}${c.within_5min_primary === 1 ? " ✓5m" : ""}</td>
          <td>${escapeHtml(q1Str)}</td>
          <td><strong>${escapeHtml(q2Str)}</strong></td>
          <td>${escapeHtml(q3Str)}</td>
          <td>${escapeHtml(eyeStr)}</td>
          <td>${c.response_latency_sec !== null && c.response_latency_sec !== undefined ? `${c.response_latency_sec}s` : "—"}</td>
        </tr>
      `;
    })
    .join("");

  const vd = (studyOverview && studyOverview.cohort_variance_decomposition) || {};
  const vdShares = vd.var_share_pct || {};
  const varianceHtml =
    vd.status === "exploratory"
      ? `
        <div class="stat-grid" style="margin-top:14px;">
          <div class="stat-card">
            <div class="stat-label">Between-Person SD</div>
            <div class="stat-val">${vd.between_person_sd ?? "—"}</div>
            <div class="stat-sub">Share: ${vdShares.between_person ?? 0}% (${vd.n_participants} users)</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Between-Session SD</div>
            <div class="stat-val">${vd.between_session_sd ?? "—"}</div>
            <div class="stat-sub">Share: ${vdShares.between_session ?? 0}% (${vd.n_sessions} sessions)</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Within-Session SD</div>
            <div class="stat-val">${vd.within_session_sd ?? "—"}</div>
            <div class="stat-sub">Share: ${vdShares.within_session ?? 0}% (${vd.n_observations} obs)</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">Cohort Grand Mean</div>
            <div class="stat-val">${vd.grand_mean ?? "—"}</div>
            <div class="stat-sub">Total SD: ${vd.total_sd ?? "—"} (0–100 VAS)</div>
          </div>
        </div>
      `
      : "";

  const gatesHtml = ((pilotReadiness && pilotReadiness.gates) || [])
    .map((g) => {
      const badgeCls = g.status === "pass" ? "emerging" : g.status === "warn" ? "preliminary" : "";
      const badgeTxt = g.status === "pass" ? "PASS" : g.status === "warn" ? "CHECK" : "PENDING";
      return `
        <div class="band-card ${g.status === "pass" ? "deep_work" : g.status === "warn" ? "review_context" : "insufficient_data"}">
          <div class="band-top">
            <span class="band-time" style="font-size:13px;">${escapeHtml(lang === "zh" ? g.title_zh : g.title_en)}</span>
            <span class="coverage-tag ${badgeCls}">${badgeTxt}</span>
          </div>
          <div class="band-suggestion">${escapeHtml(g.detail)}</div>
        </div>
      `;
    })
    .join("");

  container.innerHTML = `
    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h2 class="panel-title">Pilot Feasibility &amp; Response Burden · ${escapeHtml(settings.participant_id)}</h2>
          <p class="panel-subtitle">RQ3: Evaluate completion, ≤5-min primary alignment, response latency, completion time, and valid camera coverage.</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="ghost-btn" id="st-btn-trigger-rf">Test Reverse Feedback</button>
          <button class="ghost-btn" id="st-btn-seed-demo">Seed 6-Day Demo</button>
          <button class="ghost-btn" id="st-btn-clear-demo">Clear Demo Data</button>
        </div>
      </div>

      <div class="stat-grid">
        <div class="stat-card">
          <div class="stat-label">Scheduled Completion</div>
          <div class="stat-val">${f.completion_rate_pct !== null && f.completion_rate_pct !== undefined ? `${f.completion_rate_pct}%` : "—"}</div>
          <div class="stat-sub">${f.scheduled_completed || 0} / ${f.scheduled_prompts || 0} prompts (${f.expired_count || 0} expired)</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Primary ≤ 5 Min Reply</div>
          <div class="stat-val">${f.within_5min_primary_pct !== null && f.within_5min_primary_pct !== undefined ? `${f.within_5min_primary_pct}%` : "—"}</div>
          <div class="stat-sub">Median latency: ${f.median_response_latency_sec ?? "—"} s</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Median Survey Time</div>
          <div class="stat-val">${f.median_completion_sec !== null && f.median_completion_sec !== undefined ? `${f.median_completion_sec} s` : "—"}</div>
          <div class="stat-sub">Target: 5–8s (2 Qs) / 8–12s (3 Qs)</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Camera Valid Ratio</div>
          <div class="stat-val">${f.mean_camera_valid_ratio_pct !== null && f.mean_camera_valid_ratio_pct !== undefined ? `${f.mean_camera_valid_ratio_pct}%` : "—"}</div>
          <div class="stat-sub">Usable multimodal obs: ${f.usable_multimodal_obs || 0}</div>
        </div>
      </div>
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h3 class="panel-title">${lang === "zh" ? "预实验分阶段入组就绪度检查（Slide 7）" : "Staged Enrollment Pilot Readiness Gates (Slide 7)"}</h3>
          <p class="panel-subtitle">Verify first 2 participants × 2 days (timing, camera validity, burden, chronotype balance, and record matching) before scaling to all 6 participants.</p>
        </div>
        <span class="studio-pill">${pilotReadiness ? `${pilotReadiness.passed_gates} / ${pilotReadiness.total_gates} Passed` : "—"}</span>
      </div>
      <div class="timetable-grid">${gatesHtml}</div>
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h3 class="panel-title">Pilot Cohort Overview (${(studyOverview && studyOverview.participant_count) || 0} Participants · ${(studyOverview && studyOverview.total_sessions) || 0} Sessions)</h3>
          <p class="panel-subtitle">Individual mental fatigue trajectories (0–100) across elapsed work time — mirroring Slide 10 multi-participant analysis.</p>
        </div>
      </div>
      <div class="cohort-grid">
        ${cohortCards || `<div style="grid-column:1/-1;color:var(--ink-muted);font-size:13px;">No participant sessions yet. Start a work session or click "Seed 6-Day Demo" to preview the 6-participant cohort.</div>`}
      </div>
      ${varianceHtml}
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h3 class="panel-title">Aligned Check-in &amp; Eye-Feature Log</h3>
          <p class="panel-subtitle">Raw ordinal Q1 (with derived Focus F=7−Q1), Q2 VAS (0–100), Q3 (1–7), missingness coding, and pre-prompt eye features.</p>
        </div>
        <div class="export-bar">
          <a class="btn-primary" href="/api/export/bundle.zip" download="attune_research_bundle.zip" style="text-decoration:none;">Download Research ZIP (+ Codebook)</a>
          <a class="ghost-btn" href="/api/export/csv/checkins" download="attune_checkins.csv" style="text-decoration:none;">checkins.csv</a>
          <a class="ghost-btn" href="/api/export/csv/sessions" download="attune_sessions.csv" style="text-decoration:none;">sessions.csv</a>
          <a class="ghost-btn" href="/api/export/csv/eye_samples" download="attune_eye_samples.csv" style="text-decoration:none;">eye_samples.csv</a>
          <a class="ghost-btn" href="/api/export/csv/pvt_runs" download="attune_pvt_runs.csv" style="text-decoration:none;">pvt_runs.csv</a>
          <a class="ghost-btn" href="/api/export/json" download="attune_study_export.json" style="text-decoration:none;">JSON Bundle</a>
        </div>
      </div>

      <div class="data-table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Time (UTC)</th>
              <th>Trigger</th>
              <th>Elapsed</th>
              <th>Status</th>
              <th>Q1 Att</th>
              <th>Q2 Fat</th>
              <th>Q3 Diff</th>
              <th>Pre-Prompt Eye</th>
              <th>Latency</th>
            </tr>
          </thead>
          <tbody>
            ${checkinRows || `<tr><td colspan="9" style="text-align:center;color:var(--ink-muted);padding:18px;">No check-ins recorded yet.</td></tr>`}
          </tbody>
        </table>
      </div>
    </div>

    <div class="panel-card">
      <div class="panel-header">
        <div>
          <h3 class="panel-title">Work Context &amp; Breakpoint Event Stream</h3>
          <p class="panel-subtitle">Privacy-safe behavioral timestamps: task switches, AI agent waiting, breaks, snoozes, consent changes, and cadence counts (zero text/screen capture).</p>
        </div>
      </div>
      <div class="data-table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>Time (UTC)</th>
              <th>Event Type</th>
              <th>Elapsed</th>
              <th>Metadata</th>
            </tr>
          </thead>
          <tbody>
            ${
              (recentContextEvents || [])
                .slice(0, 15)
                .map(
                  (ev) => `
                  <tr>
                    <td>${escapeHtml((ev.timestamp_iso || "").slice(11, 19))}</td>
                    <td><span class="coverage-tag">${escapeHtml(ev.event_type)}</span></td>
                    <td>${Math.round((ev.elapsed_work_sec || 0) / 60)}m</td>
                    <td style="font-family:var(--font-mono);font-size:11px;color:var(--ink-secondary);">${escapeHtml(JSON.stringify(ev.payload || {}))}</td>
                  </tr>
                `
                )
                .join("") ||
              `<tr><td colspan="4" style="text-align:center;color:var(--ink-muted);padding:16px;">No context events recorded yet.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </div>
  `;

  container.querySelector("#st-btn-seed-demo").addEventListener("click", () => callbacks.onSeedDemo());
  container.querySelector("#st-btn-clear-demo").addEventListener("click", () => callbacks.onClearDemo());
  container.querySelector("#st-btn-trigger-rf").addEventListener("click", () => callbacks.onTriggerReverseFeedback());
}
