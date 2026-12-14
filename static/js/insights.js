/**
 * Card 05 — Mini Insights (faithful to 05/Mini Insights.png).
 */

import { renderMiniSparklineSVG } from "./charts.js";
import { ICONS, formatFocusHours } from "./i18n.js";

let activeMetric = "fatigue";

export function renderMiniInsightsCard(container, ctx) {
  const { miniInsights, settings, callbacks } = ctx;
  const lang = settings.language || "bilingual";
  const focusStr = formatFocusHours(miniInsights ? miniInsights.total_focus_sec : 0);
  const checkinsCount = miniInsights ? miniInsights.completed_checkins : 0;
  const trend = miniInsights ? miniInsights.trend : [];

  container.innerHTML = `
    <div class="card-header">
      <div class="brand-lockup">
        <span class="attune-logo-mark">${ICONS.logo}</span>
        <span class="brand-title">Attune.</span>
      </div>
      <button class="dots-btn" id="mi-btn-settings" title="Settings &amp; Study Options" aria-label="Settings">
        <span></span><span></span><span></span>
      </button>
    </div>

    <div class="kpi-pair">
      <div class="kpi-block">
        <span class="kpi-icon">${ICONS.bars}</span>
        <div>
          <div class="kpi-label">${lang === "zh" ? "专注时长" : "Focus Time"}</div>
          <div class="kpi-value" id="mi-focus-val">${focusStr}</div>
        </div>
      </div>

      <div class="kpi-block">
        <span class="kpi-icon">${ICONS.chat}</span>
        <div>
          <div class="kpi-label">${lang === "zh" ? "自评次数" : "Check-ins"}</div>
          <div class="kpi-value" id="mi-checkins-val">${checkinsCount}</div>
        </div>
      </div>
    </div>

    <div class="card-divider"></div>

    <div class="mini-chart-wrap" id="mi-sparkline-box">
      ${renderMiniSparklineSVG(trend, activeMetric)}
    </div>

    <div class="mini-chart-controls">
      <div class="seg-mini">
        <button type="button" class="${activeMetric === "fatigue" ? "active" : ""}" data-m="fatigue">
          ${lang === "zh" ? "脑力疲劳" : "Fatigue"}
        </button>
        <button type="button" class="${activeMetric === "focus" ? "active" : ""}" data-m="focus">
          ${lang === "zh" ? "正向专注 (7−Q1)" : "Focus (7−Q1)"}
        </button>
      </div>
      <button class="btn-subtle" id="mi-open-timetable" style="color:var(--brand-blue);">
        ${lang === "zh" ? "完整复盘 →" : "Timetable →"}
      </button>
    </div>
  `;

  container.querySelector("#mi-btn-settings").addEventListener("click", () => {
    callbacks.onSwitchWidgetView("settings");
  });

  container.querySelectorAll(".seg-mini button").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeMetric = btn.dataset.m;
      renderMiniInsightsCard(container, ctx);
    });
  });

  container.querySelector("#mi-open-timetable").addEventListener("click", () => {
    callbacks.onOpenFullTimetable();
  });
}
