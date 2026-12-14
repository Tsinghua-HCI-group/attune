/**
 * Bilingual copy & scientific psychometric strings for Attune.
 * Matches Attune_Questionnaire_Evidence_Based.pdf & Attune Low-Fidelity PC Design verbatim.
 */

export const ICONS = {
  logo: `<svg viewBox="0 0 32 32" fill="none"><rect width="32" height="32" rx="8" fill="#1249FF"/><path d="M5.5 22.5 C9.5 22.5, 11.8 9.5, 16 9.5 C20.2 9.5, 22.5 22.5, 26.5 22.5" stroke="#FFFFFF" stroke-width="2.6" stroke-linecap="round" fill="none"/></svg>`,
  wave: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M3 18 C6.5 18, 8.5 6, 12 6 C15.5 6, 17.5 18, 21 18"/></svg>`,
  laptop: `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="5" width="16" height="11" rx="2"/><path d="M2 19h20"/></svg>`,
  chevronDown: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>`,
  play: `<svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.5v13l10.5-6.5L8 5.5z"/></svg>`,
  pause: `<svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor"><rect x="6.5" y="5" width="3.8" height="14" rx="1.6"/><rect x="13.7" y="5" width="3.8" height="14" rx="1.6"/></svg>`,
  stop: `<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2.2"/></svg>`,
  chat: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 14a2 2 0 0 1-2 2H8l-4 4V6a2 2 0 0 1 2-2h13a2 2 0 0 1 2 2z"/><circle cx="9.5" cy="10" r="1" fill="currentColor"/><circle cx="12.5" cy="10" r="1" fill="currentColor"/><circle cx="15.5" cy="10" r="1" fill="currentColor"/></svg>`,
  camera: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="6.5" width="13.5" height="11" rx="2.5"/><path d="M16 10l5.5-3v10L16 14v-4z"/></svg>`,
  monitor: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>`,
  timer: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 1.5M9.5 2h5"/></svg>`,
  bars: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round"><path d="M5 19v-6M10 19V9M15 19v-8M20 19V5"/></svg>`,
  target: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><path d="M15 9l4-4M19 5h-3M19 5v3"/></svg>`,
  offTarget: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="6"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/></svg>`,
  batteryFull: `<svg width="26" height="18" viewBox="0 0 28 18" fill="none"><rect x="1.5" y="2" width="21" height="14" rx="3" stroke="currentColor" stroke-width="2" fill="#6B7280"/><rect x="24" y="6" width="2.5" height="6" rx="1" fill="currentColor"/></svg>`,
  batteryEmpty: `<svg width="26" height="18" viewBox="0 0 28 18" fill="none"><rect x="1.5" y="2" width="21" height="14" rx="3" stroke="currentColor" stroke-width="2" fill="#FFFFFF"/><rect x="24" y="6" width="2.5" height="6" rx="1" fill="currentColor"/></svg>`,
  mountain: `<svg width="24" height="20" viewBox="0 0 24 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 18L9.5 5l4.2 6.5L16.5 8 22 18H2z"/></svg>`,
  close: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>`,
  minus: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round"><path d="M5 12h14"/></svg>`,
};

export function pickText(lang, en, zh) {
  if (lang === "zh") return zh;
  if (lang === "en") return en;
  return `${en} / ${zh}`;
}

export function formatDurationTimer(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  const pad = (n) => String(n).padStart(2, "0");
  if (hrs > 0) return `${hrs}:${pad(mins)}:${pad(rem)}`;
  return `${pad(mins)}:${pad(rem)}`;
}

export function formatFocusHours(sec) {
  const totalMin = Math.round((sec || 0) / 60);
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  if (h === 0) return `${m} m`;
  return `${h} h ${m} m`;
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export const COPY = {
  q1: {
    badgeEn: "Task-related Attention",
    badgeZh: "任务相关性注意力",
    en: "Just before this prompt, to what extent was your attention on the current task?",
    zh: "刚才，你的注意力在多大程度上集中于当前任务？",
    clarifierEn: '"Current task" includes AI collaboration related to your chosen work goal.',
    clarifierZh: "“当前任务”指当时选定的工作目标，包括与该目标相关的 AI 协作。",
    leftEn: "On-task",
    leftZh: "完全在任务上",
    rightEn: "Off-task",
    rightZh: "完全偏离任务",
    naEn: "Not applicable",
    naZh: "无当前任务",
    unsureEn: "Unsure",
    unsureZh: "不确定",
  },
  q2: {
    badgeEn: "Mental Fatigue",
    badgeZh: "脑力疲劳 VAS",
    anchorStartEn: "Session Start Baseline",
    anchorStartZh: "工作开始基线",
    anchorEndEn: "Session End Anchor",
    anchorEndZh: "工作结束锚点",
    preEn: "Just before this prompt, how mentally fatigued did you feel?",
    preZh: "刚才，你感到多大程度的脑力疲劳？",
    nowEn: "Right now, how mentally fatigued do you feel?",
    nowZh: "此刻，你感到多大程度的脑力疲劳？",
    clarifierEn: "Mental fatigue means mental tiredness from thinking, not physical soreness or sleepiness.",
    clarifierZh: "脑力疲劳指思考或脑力活动带来的精神疲惫感，不是身体酸累或想睡觉。",
    leftEn: "Not at all mentally fatigued",
    leftZh: "完全不疲劳",
    rightEn: "Extremely mentally fatigued",
    rightZh: "极度脑力疲劳",
    tapEn: "Tap or drag a point on the line (no default)",
    tapZh: "在横线上点击或拖动一处（无默认中点）",
    unsureEn: "Unsure",
    unsureZh: "不确定",
  },
  q3: {
    badgeEn: "Perceived Task Difficulty",
    badgeZh: "主观任务难度",
    tagEn: "Occasional",
    tagZh: "扩展采样",
    en: "How difficult was the task you were performing just before this prompt?",
    zh: "刚才正在做的任务，对你来说有多难？",
    leftEn: "Very easy",
    leftZh: "非常简单",
    rightEn: "Very difficult",
    rightZh: "非常困难",
    naEn: "Not applicable",
    naZh: "未执行任务",
    unsureEn: "Unsure",
    unsureZh: "不确定",
  },
  sleepiness: {
    badgeEn: "Sleepiness (Study Only)",
    badgeZh: "困倦度（研究单独记录）",
    en: "Separately from mental fatigue, how sleepy did you feel just before this prompt?",
    zh: "与脑力疲劳区分：刚才你感到多困倦？",
    clarifierEn: "Stored separately to distinguish drowsiness from mental fatigue; never combined.",
    clarifierZh: "单独保存以区分困倦与认知疲劳，不计入疲劳总分。",
    leftEn: "Extremely alert (1)",
    rightEn: "Very sleepy (9)",
  },
};
