import { ICONS, escapeHtml as esc, formatDurationTimer } from "./i18n.js";

export const time = (ms) => formatDurationTimer(Math.ceil(ms / 1000));
const elapsed = ms => formatDurationTimer(ms / 1000);
const precise = ms => elapsed(ms) + "." + String(ms % 1000).padStart(3, "0");
export function orbitState(session, elapsedMs) {
  const active = session.status === "paused" ? session.active_ms : elapsedMs - session.paused_ms;
  const progress = Math.max(0, Math.min(1, active / session.target_ms));
  return { progress, angle: 360 * progress - 90, remaining: time(Math.max(0, session.target_ms - active)) };
}
export const duration = (ms) => {
  const minutes = Math.floor(ms / 60000);
  if (!minutes) return ms ? (ms < 1000 ? "<1 sec" : elapsed(ms)) : "0 min";
  return minutes < 60 ? minutes + " min" : Math.floor(minutes / 60) + "h " + (minutes % 60) + "m";
};
const timestamp = (ms) => new Date(ms).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "medium" });
const taskLabel = (session) => esc(session.task || "Focus session");
const date = (ms) => new Date(ms).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const clock = (ms) => new Date(ms).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
export const button = (action, text, style = "", props = "") =>
  `<button type="button" data-action="${action}" class="${style}" ${props}>${text}</button>`;
export const close = button("dismiss", ICONS.close, "round", 'aria-label="Close"');
const art = {
  Night: [75, 40, 57, 56],
  Rocket: [156, 38, 43, 59],
  Dock: [222, 49, 60, 39],
  Star: [296, 39, 59, 58],
  Dune: [373, 41, 53, 54],
  Ice: [522, 39, 51, 57],
  Saturn: [447, 46, 53, 46],
};
export function sprite(name) {
  if (name === "Earth") return '<img class="art Earth" alt="" src="/static/earth-day.png">';
  return `<svg class="art ${name}" aria-hidden="true" viewBox="${art[name].join(" ")}">
    <image href="/static/earth-sprites.png" width="1150" height="148"/></svg>`;
}

function planet(paused = false) {
  return `<span class="orbit ${paused ? "night" : ""}">
    <svg class="ring" viewBox="0 0 120 120" aria-hidden="true">
      <circle cx="60" cy="60" r="57.9" stroke="#cddfe8" />
      <circle class="arc" cx="60" cy="60" r="57.9" pathLength="1" stroke="#21c796"
        stroke-linecap="round" transform="rotate(-90 60 60)" />
    </svg>
    <span class="globe">${sprite("Earth")}${sprite("Night")}</span>
    ${sprite("Dock")}
    <span class="flight">${sprite("Rocket")}</span>
  </span>`;
}

export function shell(page, content, status = "") {
  return `<section class="shell glass">
    <header>
      <div class="brand"><svg width="30" height="26" viewBox="0 0 30 26"><path d="M2 14 C7 14 7 3 11 3 S16 22 20 22 S24 11 28 11" stroke="#006ae0" stroke-width="3.6" fill="none" stroke-linecap="round"/></svg>Attune</div>
      <nav>${["Focus", "History", "Universe", "Camera"]
        .map((name) => button(name, name, name === page ? "active" : ""))
        .join("")}</nav>
      <div class="window">${status}${button("mini", ICONS.minus, "round", 'aria-label="Minimize"')}
      ${button("close", ICONS.close, "round", 'aria-label="Close Attune"')}</div>
    </header>${content}</section>`;
}

function days(state) {
  return Array.from({ length: 7 }, (_, index) => {
    const day = new Date(state.now);
    day.setDate(day.getDate() + index - 6);
    const sessions = state.history.filter(
      (s) => new Date(s.started_ms).toDateString() === day.toDateString(),
    );
    return {
      day,
      sessions,
      active: sessions.reduce((sum, s) => sum + s.active_ms, 0),
      count: sessions.filter((s) => s.star).length,
    };
  });
}

function row(s, full = false) {
  return button(
    "review",
    `<i></i><span class="clip">${taskLabel(s)}</span>
    ${full ? `<small>${s.is_demo ? "Demo · " : ""}${s.status} · ${date(s.started_ms)}</small>` : ""}
    <small>${clock(s.started_ms)}</small><b>${duration(s.active_ms)}</b>`,
    "session-row",
    `data-id="${s.session_id}"`,
  );
}

export function home(state, plan) {
  const week = days(state);
  const today = week[6];
  const total = week.reduce((sum, d) => sum + d.active, 0);
  const max = Math.max(...week.map((d) => d.active), 1);
  const recent = [...new Set(state.history.map((s) => s.task).filter(Boolean))].slice(0, 5);
  return shell(
    "Focus",
    `<div class="columns">
    <section class="card plan">
      <div class="task">
        <input id="task" type="text" aria-label="Task (optional)" placeholder="Task (optional)"
          maxlength="120" autocomplete="off" value="${esc(plan.task)}" list="recent-tasks">
        <datalist id="recent-tasks">${recent.map((task) => `<option value="${esc(task)}"></option>`).join("")}</datalist>
      </div>
      <div class="choose">${button("minus", "−", "round", 'aria-label="Decrease duration"')}${planet()}
        ${button("plus", "+", "round", 'aria-label="Increase duration"')}</div>
      <strong class="minutes">${plan.minutes} min</strong>
      <div class="presets">${[25, 45, 60].map((n) => button("preset", n + " min", plan.minutes === n ? "selected" : "", `data-min="${n}"`)).join("")}
        ${button("custom", "Custom", [25, 45, 60].includes(plan.minutes) ? "" : "selected")}</div>
      <div class="mode">${button("mode", ICONS.camera + (plan.camera ? "Camera on" : "Timer only"), "link", `aria-pressed="${plan.camera}"`)}
        ${reminderButton(state, plan.camera)}${button("details", "Details", "link")}</div>
      ${button("start", ICONS.play + "Start focus", "primary")}
      ${button("reminders","Automatic check-ins · " + ((state.reminders.checkins || state.reminders.interval_min) && state.reminders.automatic ? "On" : "Off"),"link probe-link")}
    </section>
    <section class="summary">
      <div class="card today"><div><small>Today</small><strong>${duration(today.active)}</strong></div>
        <div class="right">${today.count} of ${state.goal} sessions<div class="segments">
        ${Array.from({ length: state.goal }, (_, i) => `<i class="${i < today.count ? "filled" : ""}"></i>`).join("")}</div></div></div>
      <div class="card week"><div class="pair"><b>Last 7 days</b><small>${date(week[0].day)} – ${date(today.day)}</small></div>
        <div class="pair"><strong>${duration(total)}</strong><small class="right">${week.reduce((n, d) => n + d.count, 0)} sessions</small></div>
        <div class="bars">${week.map((d) => `<div title="${date(d.day)} · ${duration(d.active)}"><div><i style="height:${(100 * d.active) / max}%"></i></div>${"SMTWTFS"[d.day.getDay()]}</div>`).join("")}</div></div>
      <div class="card recent"><div class="pair"><b>Recent sessions</b>${button("History", "View all", "link")}</div>
        ${state.history
          .slice(0, 2)
          .map((s) => row(s))
          .join("")}</div>
    </section>
  </div>`,
  );
}

function reminderButton(state, camera) {
  const r = state.reminders;
  const active = r.automatic && !(r.muted && state.session) && (r.interval_min || ((r.ready || r.checkins) && camera));
  return button("reminders", r.muted && state.session ? "Muted" : active && (r.checkins || r.interval_min) ? "Check-ins" : active ? "Adaptive" : "Passive",
    "link reminder" + (active ? " enabled" : ""), 'title="Refocus reminder settings"');
}

const status = (camera) =>
  button(
    "Camera",
    `<i class="indicator ${camera ? "on" : ""}"></i>Camera ${camera ? "on" : "off"}`,
    "link camera",
  );
export function widget(state, compact, panel) {
  const s = state.session;
  const paused = s.status === "paused";
  const task = taskLabel(s);
  const timer = '<strong class="timer"></strong>';
  const toggle = button(
    "collapse",
    planet(paused),
    "toggle",
    `aria-label="${compact ? "Expand" : "Collapse"} widget"`,
  );
  if (compact) return `<div class="compact">${toggle}${button("collapse", timer, "glass")}
    ${state.camera ? status(true) : ""}</div>`;
  const actions = paused
    ? button("resume", ICONS.play + "Resume", "primary")
    : button("pause", ICONS.pause + "Pause", "primary");
  const tools = paused ? "" : button("refocus", "↶ &nbsp;Refocus") + button("mark", "▱ &nbsp;Mark");
  return `<div class="float">
    <section class="glass widget ${paused ? "paused" : ""}">
      ${toggle}
      <div class="reading">
        <b title="${task}" class="clip">${paused ? "Paused" : task}</b>
        ${timer}
        ${paused ? (s.note ? `<small class="clip" title="${esc(s.note)}">Next: ${esc(s.note)}</small>` : "") : status(state.camera)}
        ${actions}
      </div>
      <div class="side">${button("collapse", ICONS.chevronDown, "round", 'aria-label="Collapse"')}
        ${paused ? status(state.camera) : ""}${tools}${button("stop", ICONS.stop + "Stop")}</div>
    </section>
    ${state.pending_probe?.mine ? probeCard(state.pending_probe.manual) : support(s, panel)}
    <div class="utilities">
      ${paused || state.pending_probe || s.refocus || s.refocus_prompt || panel ? "" : button("rateNow","Rate now","link rate-now")}
      ${!window.attuneDesktop?.widget && window === window.top && !window.opener ? button("pop", "↗ Float", "link") : ""}${reminderButton(state,state.camera)}${button("note", "Next step", "link")}
      ${paused ? "" : button("assistant", ICONS.chat + "Ask AI", "link")}${button("History", "History", "link")}
    </div></div>`;
}

function probeCard(manual) {
  return `<section class="glass probe" aria-label="Quick check-in">
    <div class="pair"><b>Quick check-in</b><small>Timer running</small></div>
    <p>Think about the past few moments.</p>
    <fieldset><legend>How focused were you on your task?</legend>
      <div class="probe-score">${[1,2,3,4,5,6].map(n=>button("probeScore",n,"",'aria-pressed="false"')).join("")}</div>
      <div class="pair"><small>1 On task</small><small>6 Off task</small></div>
    </fieldset>
    <fieldset><legend>How mentally fatigued did you feel?</legend>
      <div class="pair"><input class="unset" id="probe-fatigue" type="range" aria-label="Mental fatigue" aria-valuetext="Not answered" min="0" max="100" step="1"><output for="probe-fatigue">—</output></div>
      <div class="pair"><small>0 Not at all</small><small>100 Extreme</small></div>
    </fieldset>
    <label for="probe-context">What were you doing? <small>Optional</small></label>
    <select id="probe-context"><option value="">Choose an activity</option>
      <option value="computer">Working on the computer</option><option value="materials">Checking other material or a second screen</option>
      <option value="waiting_ai">Waiting for an AI reply</option><option value="phone">Using my phone</option>
      <option value="away">Briefly away</option><option value="other">Other</option>
    </select>
    <div class="pair">${manual ? "<small>Optional rating</small>" : button("probeMute","Mute this session","link")}${button("probeSkip",manual ? "Cancel" : "Skip")}${button("probeSubmit","Submit","primary","disabled")}</div>
  </section>`;
}

function support(s, panel) {
  let body = "";
  if (s.status === "paused") {
    body = s.reason
      ? "<h3>Reason saved</h3><p>Added to your timeline.</p>"
      : `<h3>Paused</h3><p>Add a reason if you like</p>
      <div class="choices">${["Tired", "Distracted", "Interrupted", "Other"].map((label) => button("reason", label)).join("")}</div>`;
    return `<div class="glass support">${body}</div>`;
  }
  if (s.refocus) {
    const end = (result, text, style = "") => button("endStep", text, style, `data-result="${result}"`);
    return `<div class="glass support">
      <div class="micro"><div id="countdown"></div><div><h3 class="clip">${esc(s.refocus.label)}</h3>
      <p class="clip">${taskLabel(s)}</p></div></div>
      <div id="during">${end("finish", "✓ Finish", "primary")}${end("skip", "Skip")}</div>
      <div id="after" hidden>${end("continue", "Continue", "primary")}${end("retry", "Retry")}${end("exit", "Exit")}</div>
      ${button("pause", "Pause session", "link")}</div>`;
  }
  const prompt = s.refocus_prompt;
  if (prompt?.automatic && prompt.phase === "offer" && !panel) {
    return `<div class="glass support check-in" role="status">
      <div class="pair"><strong>Still on task?</strong>${button("hide", ICONS.close, "round", 'aria-label="Dismiss reminder"')}</div>
      <p>Your eye closure was above your usual range for two minutes.</p>
      <h3 class="clip">${taskLabel(s)}</h3>
      <div class="choices">${button("refocus", "Try 30 seconds", "primary")}${button("decline", "Keep working")}</div>
      ${button("pause", "Take a break", "link")}</div>`;
  }
  if (prompt?.automatic && panel && prompt.phase === "offer") {
    return support({...s, refocus_prompt: null}, panel);
  }
  if (prompt?.phase === "rating") {
    const rate = (value, text) => button("recovery", text, "", `data-value="${value}"`);
    return `<div class="glass support"><h3>Do you feel back on task?</h3>
      <p>Optional · Your timer is still running.</p>
      <div class="choices">${rate("yes", "Yes")}${rate("partly", "Partly")}${rate("no", "No")}${rate("skipped", "Skip")}</div></div>`;
  }
  if (prompt) panel = prompt.phase === "choose" ? "refocus" : prompt.tag;
  if (!panel) return "";
  const head = (label) =>
    `<div class="pair"><strong class="right">${label}</strong>${button("hide", ICONS.close, "round", 'aria-label="Close"')}</div>`;
  if (panel === "mark") {
    body = `${head("Memory Mark")}<h2>How were you feeling?</h2>
      <div class="choices">${["In focus", "Drifting", "Tired", "Stuck"].map((label) => button("tag", label)).join("")}</div>
      <p>Choose a tag to save this moment.</p>`;
  } else if (panel === "refocus") {
    body = `${head("Refocus")}<h3 class="clip">${s.task ? "Back to " + taskLabel(s) : "Back to focus"}</h3>
      <p>Choose one small step for 30 seconds.</p>
      ${s.note ? button("savedStep", esc(s.note), "clip saved-step", `title="${esc(s.note)}"`) : ""}
      <div class="choices steps">${s.steps.map((t) => button("step", esc(t))).join("")}${button("step","Custom…","link")}</div>`;
  } else {
    body = `${head("Mark saved")}<h3>${esc(panel)}</h3><p>Added to your timeline.</p>
      ${panel === "Tired" ? button("pause", "Take a break", "primary") : panel === "In focus" ? "" : button("refocus", "Try 30 seconds", "primary")}
      ${button(prompt ? "decline" : "hide", "Keep working")}`;
  }
  return `<div class="glass support">${body}</div>`;
}

const stars = (n) => `<span class="reward">${sprite("Star")}${n} star${n === 1 ? "" : "s"}</span>`;
export function universe(state) {
  const entries = Object.entries(state.planets);
  const next = entries.find(([, limit]) => state.stars < limit);
  return shell(
    "Universe",
    `<section class="card universe">
    <div class="pair"><h1>My universe</h1>${stars(state.stars)}</div>
    <p>Finish a session to earn a star.</p><div class="solar">
      ${entries
        .map(
          ([name, limit]) => `<div class="world world-${name}">${sprite(name)}
      <b>${name} · ${!limit ? "Home" : state.stars >= limit ? "Unlocked" : limit + " stars"}</b></div>`,
        )
        .join("")}
    </div>
    <h3>${next ? `${next[1] - state.stars} more star${next[1] - state.stars === 1 ? "" : "s"} to unlock ${next[0]}` : "All planets unlocked"}</h3>
  </section>`,
  );
}

export function completion(state, s) {
  const summary = state.last_ratings?.session_id === s.session_id ? state.last_ratings : null;
  const today = days(state)[6];
  return shell(
    "Focus",
    `<div class="columns">
    <section class="card complete">
      <h1>${s.star ? "Session complete" : "Session stopped"}</h1>
      <p class="task-summary"><span class="clip" title="${taskLabel(s)}">${taskLabel(s)}</span> · ${duration(s.active_ms)}</p>
      ${
        s.star
          ? `<div class="launch">
        <div class="sun"></div><div class="horizon"></div>
        <svg class="trail" viewBox="0 0 460 320">
          <path pathLength="1" d="M0 300 C125 65 296 221 405 55"/>
          <g class="launch-rocket"><g transform="translate(-23,-62) scale(1.07)">
            <svg width="43" height="59" viewBox="156 38 43 59">
              <image href="/static/earth-sprites.png" width="1150" height="148"/>
            </svg>
          </g></g>
        </svg>
        ${[
          [12, 33],
          [26, 15],
          [52, 31],
          [78, 14],
          [81, 53],
          [40, 56],
          [67, 38],
          [17, 59],
        ]
          .map(([x, y], i) => `<i style="left:${x}%;top:${y}%;animation-delay:${880 + 70 * i}ms">✦</i>`)
          .join("")}
        <div class="earned">${stars(1).replace("1 star", "+1 star")}</div></div>
        <div class="replay">${button("skipLaunch", "Skip animation", "link")}${button("replay", "Replay", "link")}</div>`
          : planet()
      }
    </section>
    <section class="finish">
      <div class="card"><h3>Today’s goal</h3>
        <div class="pair"><strong>${today.count} of ${state.goal} sessions</strong><b>${duration(today.active)}</b></div>
        ${summary ? `<div class="rating-summary">${summary.count ?
          `<b>${summary.count} in-session check-in${summary.count === 1 ? "" : "s"}</b>
          <small>Last attention ${summary.latest["1"] ?? "—"}/6 · Last fatigue ${summary.latest["2"] ?? "—"}/100</small>`
          : "<small>No in-session ratings</small>"}</div>` : ""}
        ${s.rated_ms ? "<small>Session ratings saved</small>" : button("endRating", "Rate focus & fatigue (optional)", "link")}
        <div class="goals">${today.sessions
          .filter((item) => item.star)
          .slice(0, state.goal)
          .map((item) => `<b>✓ &nbsp;${duration(item.active_ms)}</b>`)
          .join("")}</div>
        ${button("review", "View session history　→", "primary", `data-id="${s.session_id}"`)}
        ${button("Focus", "✓　Done for today", "primary")}</div>
      <div class="card"><small>Next time</small><h2 class="clip" title="${esc(s.note)}">${esc(s.note) || "Add your next step"}</h2>
        <div class="pair">${button("note", "Edit note", "primary")}${button("break", "Take a 10 min break", "primary")}</div></div>
    </section></div>`,
    "Camera stopped",
  );
}

export function historyList(state) {
  return shell(
    "History",
    `<section class="card history"><div class="pair"><h1>Session history</h1>
    ${button("Focus", state.session ? "Return to work" : "Plan a session", "link")}</div>
    ${state.demo ? "" : `<div class="card pair study-export fatigue-export">
      <div><h3>Fatigue report</h3>
        <p>Up to three recent sessions with fatigue ratings. Active time excludes pauses.</p>
        <small id="fatigueHint">Finish a session with a fatigue rating to view your report.</small>
      </div>
      <span id="fatigueFiles" hidden>
        <button type="button" id="showFatigue" aria-controls="fatiguePanel" aria-expanded="false">View report</button>　
        <a download href="/api/earth/fatigue.png">Chart (PNG)</a>　
        <a class="primary" download href="/api/earth/fatigue.pdf">Report (PDF)</a>
      </span>
    </div>
    <iframe id="fatiguePanel" title="Mental fatigue report" hidden></iframe>
    <div class="card pair study-export">
      <div><h3>Study export · ${esc(state.study_code)}</h3>
        <p>${state.history.length} finished sessions · Includes timestamps, activity, eye measurements and ratings.
        Excludes task text, notes and AI conversations.</p>
        ${state.session ? "<small>End the current session to include it.</small>" : ""}
      </div>
      ${button("privacy", "Manage eye data", "link")}
      ${state.history.length ? '<a class="primary" download href="/api/earth/study.zip">Export study ZIP</a>' : ""}
    </div>`}
    ${state.history.map((s) => row(s, true)).join("") || "<p>No sessions yet.</p>"}</section>`,
  );
}

function chart(data, question, minimum, maximum, color) {
  const end = Math.max(1, data.session.active_ms + data.session.paused_ms);
  const sx = (t) => 42 + (384 * t) / end;
  const sy = (v) => 166 - (140 * (v - minimum)) / (maximum - minimum);
  let previous;
  const ratings = data.rating_points.filter(a => a.question === question);
  const process = ratings.filter(a => a.source !== "end");
  const shown = process.filter(a => a.shown).length;
  const answered = process.filter(a => a.value != null).length;
  const pauses = data.events.filter(e => e.kind === "Pause").map(e => e.at_ms);
  const points = ratings
    .map((a) => {
      if (a.value === null) {
        previous = null;
        return "";
      }
      const x = sx(a.at_ms), y = sy(a.value);
      const finish = a.source === "end";
      const line = !finish && previous && !pauses.some(t=>t>=previous.time && t<=a.at_ms)
        ? `<line x1="${previous.x}" y1="${previous.y}" x2="${x}" y2="${y}" stroke="${color}" stroke-width="2" stroke-dasharray="5 4"/>`
        : "";
      previous = { x, y, time:a.at_ms };
      const source = {manual:"Self-initiated rating",periodic:"Timed check-in",ai:"Ask AI",end:"Session end",closure_rise:"Check-in · closure rise",
        visibility_return:"Check-in · visibility return",scheduled_control:"Control"}[a.source] || "Check-in";
      const label = precise(a.at_ms) + " · " + a.value + " · " + source;
      const shape = finish ? '<path d="M0 -7 L7 0 L0 7 L-7 0Z" fill="#ad5700"/>'
        : a.source === "manual" ? '<path d="M0 -7 L7 6 H-7Z" fill="#7344a1"/>'
        : a.source === "ai" ? '<circle r="6" fill="#0067c8"/>' : '<rect x="-6" y="-6" width="12" height="12" rx="2" fill="#008479"/>';
      return `${line}<g transform="translate(${x} ${y})" tabindex="0" aria-label="${label}"><title>${label}</title>
        ${shape}<text y="-10" fill="${color}" font-weight="bold">${a.value}</text></g>`;
    })
    .join("");
  return `<svg viewBox="0 0 460 212" class="chart" text-anchor="middle">
    ${[minimum, Math.floor(maximum / 2), maximum]
      .map(
        (v) => `<text x="16" y="${sy(v) + 5}">${v}</text>
    <path d="M42 ${sy(v)}H426" stroke="#d3e0e8"/>`,
      )
      .join("")}
    ${[0, 1, 2, 3].map((i) => `<text x="${sx((i * end) / 3)}" y="197">${elapsed((i * end) / 3)}</text>`).join("")}
    ${points}</svg><small>${answered ? "" : "No in-session ratings · "}${shown} shown · ${answered} answered</small>`;
}

export function review(data) {
  const s = data.session;
  return shell(
    "History",
    `<div class="pair"><div><h2>Session review</h2>
    <p class="review-title">${taskLabel(s)} · ${duration(s.active_ms)} working · ${duration(s.paused_ms)} paused</p>
    <small>${timestamp(s.started_ms)}${s.ended_ms ? " – " + timestamp(s.ended_ms) : ""} · ${esc(s.status)}</small></div>
    ${s.is_demo ? "Demo session" : `<a href="/api/earth/review/${s.session_id}?export=1">Personal JSON (includes notes)</a>`}</div>
    ${s.rated_ms ? `<p>End of session · Attention ${s.end_attention}/6 · Mental fatigue ${s.end_fatigue}/100</p>` : ""}
    <div class="columns"><div class="card"><h2>Attention</h2><small>1 on task　·　6 off task</small>
      ${chart(data, 1, 1, 6, "#0067c8")}</div><div class="card"><h2>Mental fatigue</h2><small>0–100</small>
      ${chart(data, 2, 0, 100, "#008495")}</div></div>
    <p class="rating-legend">● Ask AI　<span>■ Check-in</span>　<span style="color:#7344a1">▲ Rate now</span>　<b>◆ Session end</b><br>
      <small>Points are actual responses. Dashed lines are visual guides only.</small></p>
    ${data.probes?.length ? `<div class="card events"><h2>Check-ins</h2>
      ${data.probes.map(p=>`<p>${precise(p.shown_ms ?? p.trigger_ms)} · ${esc(({manual:"Rate now",periodic:"Timed check-in"})[p.source] || p.source)} · ${esc(p.status)}
      ${p.suppression_reason ? " · " + esc(p.suppression_reason) : ""}${p.context_code ? " · " + esc(p.context_code) : ""}</p>`).join("")}</div>` : ""}
    ${data.refocus?.length ? `<div class="card events"><h2>Refocus</h2>
      ${data.refocus.map((r) => `<p>${precise(r.started_ms ?? r.offered_ms)} · ${r.source === "adaptive" ? "Adaptive · " : ""}${esc(r.step || "Suggestion")}
      · ${esc(r.outcome || "Pending")}${r.duration_ms == null ? "" : " · " + precise(r.duration_ms)}
      ${r.recovery ? " · Back on task: " + esc(r.recovery) : ""}</p>`).join("")}</div>` : ""}
    ${data.signals?.samples ? `<div class="card events"><h2>Eye signals during work</h2>
      <p>${data.signals.valid} of ${data.signals.samples} valid frames · ${duration(data.signals.valid_ms)} valid time</p>
      <p>Mean EAR ${data.signals.ear ?? "—"}　 PERCLOS ${data.signals.perclos == null ? "—" : data.signals.perclos + "%"}
       　 Blinks ${data.signals.blinks ?? "—"}</p>
      <small>${s.eye_open ? "Personal calibration" : "Default threshold"} · Excludes pauses. These measurements do not determine attention.</small></div>` : ""}
    <div class="card events"><h2>Session events</h2>
      <div>${data.events
        .map(
          (
            e,
          ) => `<div><small>${precise(e.at_ms)}</small><b>${esc(e.kind)}${e.label ? " · " + esc(e.label) : ""}</b>
        ${
          e.kind === "AI waiting"
            ? data.answers
                .filter((a) => e.wait_id ? a.wait_id === e.wait_id : a.request_ms === e.at_ms)
                .map((a) => `<small>Q${a.question} · ${a.value ?? esc(a.status)}
                  ${a.answered_ms == null ? "" : " at " + precise(a.answered_ms)}</small>`)
                .join("")
            : ""
        }</div>`,
        )
        .join("")}</div>
      <small>Elapsed time (mm:ss.sss) · Dots are self-reports. Lines guide the eye.</small>
      ${s.note ? `<p>Next: ${esc(s.note)}</p>` : ""}</div>`,
  );
}
