import { api, apiRequest } from "./api.js";
import { ICONS, escapeHtml as esc } from "./i18n.js";
import {
  button,
  close,
  time,
  home,
  widget,
  orbitState,
  historyList,
  universe,
  completion,
  review,
} from "./earthViews.js";
import { SessionCamera, cameraPage } from "./earthCamera.js";
import { assistant } from "./earthAssistant.js";

const root = document.querySelector("main");
const dialog = document.querySelector("dialog");
const notice = document.querySelector("#notice");
// Task text belongs to one session, including when upgrading from saved presets.
const preferences = JSON.parse(localStorage.getItem("earth-plan") || "{}") || {};
const plan = { task: "", minutes: preferences.minutes ?? 45, camera: preferences.camera ?? true };
let data,
  synced,
  selected,
  previewError = "",
  page = "Focus",
  panel = "",
  compact = false,
  opened = 0;
let cameraFromFloat = false, restoreCompact = false;
let busy = false,
  alertTimer,
  floating,
  latestRequest = 0;
const desktop = window.attuneDesktop;
const popup = desktop?.widget || location.search.includes("mode=widget") && (window.opener || window.parent !== window);
document.body.classList.toggle("popup", !!popup);
const camera = new SessionCamera(
  (error) => {
    previewError = error;
    if (data.session) {
      notify(error);
      desktop?.cameraNotice();
    }
    render();
  },
  () => data.session,
);
const ai = assistant(command, () => data);

function inspectCamera() {
  if (desktop?.widget) return desktop.inspectCamera();
  if (camera.socket || data.camera) navigate("Camera");
  else planCamera();
}
desktop?.onInspectCamera(() => {
  if (!data?.session) return;
  cameraFromFloat = true;
  inspectCamera();
});
desktop?.onCameraNotice(() => notify("Camera disconnected. Timer continues."));

function returnToWork() {
  navigate("Focus");
  if (cameraFromFloat && data.session) desktop?.float();
  cameraFromFloat = false;
}

function notify(message) {
  if (dialog.open) dialog.append(notice);
  else document.body.append(notice);
  notice.textContent = message;
  clearTimeout(alertTimer);
  alertTimer = setTimeout(() => (notice.textContent = ""), 4000);
}
function savePlan() {
  localStorage.setItem("earth-plan", JSON.stringify({ minutes: plan.minutes, camera: plan.camera }));
  render();
}
function modal(content) {
  document.body.append(notice);
  dialog.innerHTML = close + content;
  if (!dialog.open) dialog.showModal();
}
function promptText(title, value, submit, type = "text") {
  modal(`<form><h2>${title}</h2><input aria-label="${title}" type="${type}" value="${esc(String(value))}"
    ${type === "number" ? 'step="any" min="0.001" required' : 'maxlength="120"'}><button class="primary">Save</button></form>`);
  const input = dialog.querySelector("input");
  input.select();
  dialog.querySelector("form").onsubmit = (e) => {
    e.preventDefault();
    if (!input.value.trim() && title !== "Next step") return;
    dialog.close();
    submit(input.value.trim());
  };
}
function planCamera() {
  previewError = "";
  modal(`<div class="symbol">${ICONS.camera}</div><h2>Camera &amp; input activity</h2>
    <p>Camera stays on during pauses. Eye measurements and time since input in this app are stored locally.
    ${data.reminders.automatic ? "After 10 valid minutes, eye changes can trigger optional Refocus reminders." : "Automatic reminders are off."}
    No video, screen images or key content are saved.</p>
    <p>Preview is not saved. Turn the camera off at any time. Device access is separate from study participation.
    Records stay on this device until deleted. Manage eye data in History.</p>
    ${button("allow", "Allow & preview", "primary")}
    ${data.session ? "" : button("timer", "Timer only", "link")}${button("dismiss", "Cancel", "link")}`);
}
function navigate(next) {
  if (page === "Camera" && next !== "Camera" && (!data.session || !camera.latest)) camera.stop();
  page = next;
  panel = "";
  compact = false;
  render();
}
function currentTime() {
  if (!data.session) return 0;
  return data.session.elapsed_ms + Math.max(0, performance.now() - synced);
}

function paint() {
  if (!data) return;
  const s = data.session;
  const elapsed = currentTime();
  if (s) {
    const { progress, angle, remaining } = orbitState(s, elapsed);
    const orbit = root.querySelector(".orbit");
    if (orbit) {
      orbit.style.setProperty("--angle", angle + "deg");
      orbit.style.setProperty("--progress", progress);
      orbit.style.setProperty("--visible", progress ? 1 : 0);
    }
    const timer = root.querySelector(".timer");
    if (timer) {
      timer.textContent = remaining;
      if (timer.textContent.length > 5) timer.style.fontSize = "clamp(18px,5vw,29px)";
    }
    const countdown = root.querySelector("#countdown");
    if (s.refocus && countdown) {
      const left = Math.max(0, s.refocus.until - elapsed);
      countdown.textContent = Math.ceil(left / 1000) + "s";
      countdown.style.setProperty("--left", left / 300 + "%");
      const changedPhase = root.querySelector("#during").hidden !== !left;
      root.querySelector("#during").hidden = !left;
      root.querySelector("#after").hidden = !!left;
      if (changedPhase) resizeFloat();
    }
  }
  const rest = root.querySelector("#rest");
  if (rest) rest.textContent = time(Math.max(0, data.break_ms - performance.now() + synced));
}

function render() {
  const previous = root.querySelector(".toggle .orbit");
  const before = previous?.getBoundingClientRect();
  const oldShip = previous && getComputedStyle(previous.querySelector(".flight")).transform;
  const previousLayers = previous && Array.from(previous.querySelectorAll(".Night,.Dock,.Earth,.ring"),
    node => getComputedStyle(node).opacity);
  const s = data.session;
  if (page === "Camera") {
    root.innerHTML = cameraPage(s, camera.socket, data.camera, previewError);
    camera.attach();
  } else if (page === "History") root.innerHTML = historyList(data);
  else if (page === "Review") root.innerHTML = review(selected);
  else if (page === "Universe") root.innerHTML = universe(data);
  else if (s) root.innerHTML = widget(data, compact, panel);
  else if (data.break_ms)
    root.innerHTML = `<div class="glass support"><h3>Take a break</h3><strong id="rest" class="timer"></strong>${button("endBreak", "Back to focus", "primary")}</div>`;
  else if (page === "Finish" && selected) root.innerHTML = completion(data, selected);
  else root.innerHTML = home(data, plan);
  if (data.demo && !document.querySelector(".demo")) {
    const controls = document.createElement("aside");
    controls.className = "demo";
    controls.innerHTML = `Demo · temporary data ${button("seek", "Jump to…")} ${[1, 30, 120, 732, 960, 1680].map((n) => button("jump", "+" + time(n * 1000), "", `data-sec="${n}"`)).join("")}`;
    document.body.append(controls);
  }
  const launch = root.querySelector(".launch");
  if (launch) {
    const skip = root.querySelector('[data-action="skipLaunch"]');
    const animations = launch.getAnimations({ subtree: true });
    Promise.allSettled(animations.map(a => a.finished)).then(() => { skip.hidden = true; });
  }
  paint();
  const orbit = root.querySelector(".toggle .orbit");
  if (orbit && before && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    const after = orbit.getBoundingClientRect();
    const easing = "cubic-bezier(.2,0,0,1)";
    if (before.width !== after.width) {
      const dx = before.x + before.width / 2 - after.x - after.width / 2;
      const dy = before.y + before.height / 2 - after.y - after.height / 2;
      orbit.animate(
        [
          { transform: `translate(${dx}px,${dy}px) scale(${before.width / after.width})` },
          { transform: "none" },
        ],
        { duration: 200, easing },
      );
    }
    if (previous.classList.contains("night") !== orbit.classList.contains("night")) {
      const pause = s.status === "paused";
      const ship = orbit.querySelector(".flight");
      const duration = pause ? 240 : 280;
      ship.animate([{ transform: oldShip }, { transform: getComputedStyle(ship).transform }], {
        duration,
        easing,
      });
      for (const [index, layer] of orbit.querySelectorAll(".Night,.Dock,.Earth,.ring").entries()) {
        const opacity = Number(getComputedStyle(layer).opacity);
        layer.animate([{ opacity: previousLayers[index] }, { opacity }], { duration, easing });
      }
    }
  }
  resizeFloat();
}

function update(next) {
  const prev = data?.session;
  const s = next.session;
  if (camera.socket && next.clock_ms) camera.clockOffset = next.clock_ms - performance.now();
  const changed =
    !data ||
    prev?.session_id !== s?.session_id ||
    prev?.status !== s?.status ||
    prev?.reason !== s?.reason ||
    prev?.note !== s?.note ||
    prev?.refocus?.id !== s?.refocus?.id ||
    prev?.refocus_prompt?.id !== s?.refocus_prompt?.id ||
    prev?.refocus_prompt?.phase !== s?.refocus_prompt?.phase ||
    data.reminders.ready !== next.reminders.ready ||
    data.reminders.automatic !== next.reminders.automatic ||
    data.camera !== next.camera ||
    !!data.break_ms !== !!next.break_ms ||
    data.history[0]?.note !== next.history[0]?.note ||
    data.history[0]?.session_id !== next.history[0]?.session_id;
  if (data?.camera && !next.camera && camera.stream) camera.stop();
  if (!data || Boolean(prev) !== Boolean(s)) desktop?.active(!!s);
  const offered = s?.refocus_prompt?.automatic && s.refocus_prompt.phase === "offer";
  if (offered && prev?.refocus_prompt?.id !== s.refocus_prompt.id && compact) {
    restoreCompact = true;
    compact = false;
  } else if (!offered && restoreCompact) {
    compact = !!s && !s.refocus && !s.refocus_prompt && !panel && s.status === "running";
    restoreCompact = false;
  }
  data = next;
  synced = performance.now();
  if (s && s.status !== "running" && !document.getElementById("assistant").hidden) ai.cancel();
  if (prev?.session_id !== s?.session_id || prev?.status !== s?.status) {
    dialog.close();
    panel = "";
    compact = false;
    page = "Focus";
  }
  if (s && prev?.session_id !== s.session_id) {
    plan.task = "";
    camera.resetPreview();
  }
  if (prev?.status === "paused" && s?.status === "running" && s.note) notify("Next: " + s.note);
  if (prev && prev.session_id !== s?.session_id) {
    cameraFromFloat = false;
    camera.stop();
    ai.cancel();
    if (floating && !floating.closed) floating.close();
    selected = data.history.find((item) => item.session_id === prev.session_id);
    if (!s && selected) page = "Finish";
  }
  if (changed) render();
  else paint();
}
async function sync(payload) {
  const id = ++latestRequest;
  const next = await apiRequest("/api/earth", payload ? { method: "POST", body: payload } : {});
  if (id === latestRequest) update(next);
}
async function command(action, fields = {}) {
  try {
    await sync({ action, session_id: data.session?.session_id, pause_id: data.session?.pause_id, ...fields });
  } catch (err) {
    notify(err.message);
  }
}
async function start(withCamera) {
  if (data.session) return;
  if (!withCamera) camera.stop();
  dialog.close();
  await command("start", {
    task: plan.task,
    target_ms: Math.round(plan.minutes * 60000),
    camera: withCamera,
  });
}
function resizeFloat() {
  if (!popup) return;
  if (desktop?.widget) {
    const expanded = !document.getElementById("assistant").hidden || !root.querySelector(".float,.compact");
    desktop.resize(expanded ? 540 : compact ? 178 : 472, expanded ? 740 : root.offsetHeight + 50);
    return;
  }
  if (!document.getElementById("assistant").hidden) {
    window.parent.resizeTo(500, Math.min(760, screen.availHeight));
    return;
  }
  const host = window.parent;
  const width = compact ? 174 : 490;
  const room = document.querySelector(".paused + .support") ? 410 : 265;
  const height = Math.min(
    screen.availHeight,
    Math.max(compact ? 0 : room, root.offsetHeight + 19) + host.outerHeight - host.innerHeight,
  );
  if (host === window) host.moveBy(host.outerWidth - width, 0);
  host.resizeTo(width, height);
}
async function popOut() {
  if (desktop) return desktop.float();
  if (floating && !floating.closed) return floating.focus();
  if (window.documentPictureInPicture) {
    try {
      floating = await documentPictureInPicture.requestWindow({ width: 490, height: 570 });
      const iframe = floating.document.createElement("iframe");
      iframe.src = "/?mode=widget";
      iframe.style = "width:100%;height:100%;border:0;display:block";
      floating.document.body.style = "margin:0;height:100vh";
      floating.document.body.append(iframe);
      return;
    } catch {
      /* Regular popups also work in browsers without document PiP. */
    }
  }
  floating = window.open("/?mode=widget", "attuneFocus", "popup,width=500,height=580");
  if (!floating) notify("Allow pop-ups to use the floating window.");
}
async function act(btn) {
  const action = btn.dataset.action;
  const label = btn.textContent;
  const s = data.session;
  const attempt_id = s?.refocus?.id ?? s?.refocus_prompt?.id ?? null;
  switch (action) {
    case "Focus":
    case "History":
    case "Universe":
      navigate(action);
      break;
    case "close":
      if (s) return act({ dataset: { action: "stop" } });
      camera.stop();
      window.close();
      root.innerHTML = `<div class="glass support">${button("Focus", "Open Attune", "primary")}</div>`;
      break;
    case "mini":
      if (desktop) return desktop.minimize();
      if (s) {
        navigate("Focus");
        compact = true;
        render();
      } else {
        camera.stop();
        root.innerHTML = button("Focus", "Attune", "glass");
      }
      break;
    case "preset":
      plan.minutes = Number(btn.dataset.min);
      savePlan();
      break;
    case "custom":
      promptText(
        "Minutes",
        plan.minutes,
        (value) => {
          if (!Number.isSafeInteger(Math.round(Number(value) * 60000)) || Number(value) <= 0) {
            notify("Enter a positive duration within the timer range.");
            return;
          }
          plan.minutes = Number(value);
          savePlan();
        },
        "number",
      );
      break;
    case "minus":
    case "plus":
      plan.minutes = Math.max(1, plan.minutes + (action === "plus" ? 5 : -5));
      savePlan();
      break;
    case "mode":
      plan.camera = !plan.camera;
      savePlan();
      break;
    case "reminders": {
      const r = data.reminders;
      const minutes = Math.floor(r.required_ms / 60000);
      modal(`<h2>Refocus reminders</h2>
        <p>${r.ready ? "Baseline " + r.baseline_pct + "% · Reminder threshold " + r.threshold_pct + "%"
          : "Passive · " + time(Math.floor(r.valid_ms / 1000)*1000) + " of " + minutes + " min of valid eye data"}</p>
        <progress max="${r.required_ms}" value="${r.valid_ms}"></progress>
        <p>Auto switches to Adaptive after ${minutes} valid minutes across sessions. Two minutes of higher eye closure can prompt a check-in. Timer only stays passive.</p>
        <p>At most 3 per hour, at least 5 minutes apart. Prompts close after 15 seconds.</p>
        ${button("setAuto", r.automatic ? "✓ Auto" : "Auto", r.automatic ? "primary" : "")}
        ${button("setPassive", !r.automatic ? "✓ Always passive" : "Always passive", !r.automatic ? "primary" : "")}`);
      break;
    }
    case "setAuto":
    case "setPassive":
      dialog.close();
      await command("reminders", { automatic: action === "setAuto" });
      break;
    case "details":
    case "retryCamera":
      planCamera();
      break;
    case "start":
      if (plan.camera) planCamera();
      else await start(false);
      break;
    case "timer":
      await start(false);
      break;
    case "Camera":
      inspectCamera();
      break;
    case "allow":
      btn.disabled = true;
      btn.textContent = "Waiting…";
      try {
        await api.setEyeConsent(true, false);
      } catch (error) {
        btn.disabled = false;
        btn.textContent = "Allow & preview";
        throw error;
      }
      if (!dialog.open || !btn.isConnected) return;
      dialog.close();
      camera.start();
      navigate("Camera");
      break;
    case "calibrate":
      camera.calibrate();
      break;
    case "privacy":
      modal(`<h2>Eye data on this device</h2>
        <p>Stop the camera and withdraw eye access for this profile. You can allow it again later.
        Removing saved eye samples also clears personal calibration, including Study Studio eye samples.
        Sessions, ratings and previously exported files remain.</p>
        ${button("withdraw", "Withdraw access")}
        ${button("confirmPurge", "Remove eye samples…", "link")}
        ${button("dismiss", "Cancel", "link")}`);
      break;
    case "confirmPurge":
      modal(`<h2>Delete this profile’s eye samples?</h2><p>This cannot be undone.</p>
        ${button("purge", "Withdraw and delete")}${button("dismiss", "Cancel", "primary")}`);
      break;
    case "purge":
    case "withdraw":
      camera.stop();
      await api.setEyeConsent(false, action === "purge");
      dialog.close();
      await sync();
      notify(action === "purge" ? "Eye samples removed." : "Eye access withdrawn.");
      break;
    case "continue":
      await start(true);
      break;
    case "cancelCamera":
      camera.stop();
      navigate("Focus");
      break;
    case "off":
      camera.stop();
      await api.setEyeConsent(false, false);
      await command("camera_off");
      returnToWork();
      notify("Camera off.");
      break;
    case "return":
      returnToWork();
      break;
    case "collapse":
      if (s?.refocus_prompt?.automatic && s.refocus_prompt.phase === "offer") {
        restoreCompact = false;
        await command("dismiss_refocus", { attempt_id });
      }
      compact = !compact;
      render();
      break;
    case "pop":
      await popOut();
      break;
    case "pause":
    case "resume":
      await command(action);
      break;
    case "reason":
      await command("reason", { label });
      break;
    case "mark":
      if (s.refocus) await command("exit_refocus", { attempt_id, result: "mark" });
      if (s.refocus_prompt) await command("dismiss_refocus", { attempt_id });
      opened = Math.round(currentTime());
      panel = "mark";
      render();
      break;
    case "tag":
      panel = ["Drifting", "Stuck"].includes(label) ? "" : label;
      await command("mark", { label, opened_ms: opened });
      render();
      break;
    case "decline":
    case "hide":
      panel = "";
      if (s.refocus_prompt) await command("dismiss_refocus", { attempt_id, decline: action === "decline" });
      render();
      break;
    case "refocus":
      if (s.refocus) break;
      if (s.refocus_prompt?.phase === "offer") {
        await command("accept_refocus", { attempt_id });
      } else {
        if (s.refocus_prompt?.phase === "rating") await command("dismiss_refocus", { attempt_id });
        panel = "refocus";
        render();
      }
      break;
    case "savedStep":
    case "step": {
      panel = "";
      const startStep = (value) => command("refocus", { label: value, attempt_id, session_id: s.session_id });
      if (action === "savedStep") await startStep(s.note);
      else if (label === "Custom…") promptText("One small step", "", startStep);
      else await startStep(label);
      break;
    }
    case "endStep":
      panel = "";
      await command("exit_refocus", { attempt_id, result: btn.dataset.result });
      break;
    case "recovery":
      await command("rate_refocus", { attempt_id, value: btn.dataset.value });
      break;
    case "note": {
      const item = s || selected;
      promptText("Next step", item.note, async (note) => {
        await command("note", { note, session_id: item.session_id });
        item.note = note;
        render();
      });
      break;
    }
    case "stop":
      modal(`<h2>End this session?</h2><p>Your actual work time will be saved. Finish the full goal to earn a star.</p>
        ${button("confirm", "End session", "primary")}${button("dismiss", "Cancel")}`);
      break;
    case "confirm":
      dialog.close();
      camera.stop();
      await command("stop");
      break;

    case "endRating": {
      const item = selected;
      modal(`<form class="end-rating"><h2>How did that session feel?</h2>
        <label>Attention · 1 on task to 6 off task
          <input name="attention" type="number" min="1" max="6" required></label>
        <label>Mental fatigue · 0 none to 100 extreme
          <input name="fatigue" type="number" min="0" max="100" required></label>
        <button type="submit" class="primary">Save ratings</button>
        ${button("dismiss", "Skip", "link")}</form>`);
      const form = dialog.querySelector("form");
      form.onsubmit = async (event) => {
        event.preventDefault();
        const submit = form.querySelector('[type="submit"]');
        submit.disabled = true;
        try {
          const result = await apiRequest("/api/earth", { method: "POST", body: {
            action: "end_rating", session_id: item.session_id,
            attention: form.elements.attention.valueAsNumber, fatigue: form.elements.fatigue.valueAsNumber,
          }});
          if (selected === item && form.isConnected) {
            selected = result.history.find((s) => s.session_id === item.session_id) || item;
            dialog.close();
            render();
          }
        } catch (err) {
          submit.disabled = false;
          notify(err.message);
        }
      };
      break;
    }
    case "review":
      selected = await apiRequest("/api/earth/review/" + btn.dataset.id);
      navigate("Review");
      break;
    case "skipLaunch":
      root.querySelector(".launch")?.getAnimations({ subtree: true }).forEach((animation) => animation.finish());
      btn.hidden = true;
      break;
    case "replay":
      render();
      break;
    case "break":
    case "endBreak":
      page = "Focus";
      await command("break", { start: action === "break" });
      break;
    case "assistant":
      ai.open();
      resizeFloat();
      break;
    case "seek":
      promptText("Jump to elapsed seconds", Math.floor(currentTime() / 1000) + 1, (seconds) => {
        const delta = Math.round(Number(seconds) * 1000 - currentTime());
        if (delta > 0) command("advance", { ms: delta });
        else notify("Choose a time later in this session.");
      }, "number");
      break;
    case "jump":
      await command("advance", { ms: Number(btn.dataset.sec) * 1000 });
      break;
  }
}

document.addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-action]");
  if (!btn || btn.closest("#assistant")) return;
  if (btn.dataset.action === "dismiss") {
    const cameraDialog = dialog.querySelector('[data-action="allow"]');
    dialog.close();
    if (cameraDialog && cameraFromFloat) returnToWork();
    return;
  }
  if (busy) return;
  busy = true;
  try {
    await act(btn);
  } catch (err) {
    notify(err.message);
  } finally {
    busy = false;
  }
});
root.addEventListener("input", (e) => {
  if (e.target.id === "task") plan.task = e.target.value;
});
dialog.addEventListener("cancel", () => {
  if (cameraFromFloat && dialog.querySelector('[data-action="allow"]')) returnToWork();
});
window.addEventListener("pagehide", () => {
  camera.stop();
  ai.cancel();
});
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && !busy) sync().catch(() => camera.stop());
});
async function poll() {
  try {
    if (!busy) await sync();
  } catch {
    camera.stop();
    notify("Local server disconnected. Reconnecting…");
  }
  setTimeout(poll, data?.session || camera.socket ? 350 : 1000);
}
new MutationObserver(resizeFloat).observe(document.getElementById("assistant"), {
  attributes: true,
  attributeFilter: ["hidden"],
});
poll();
setInterval(paint, 100);
