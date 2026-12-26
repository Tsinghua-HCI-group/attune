import { api, apiRequest } from "./api.js";
import { ICONS, escapeHtml as esc } from "./i18n.js";
import {
  button,
  close,
  time,
  home,
  widget,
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
const plan = JSON.parse(localStorage.getItem("earth-plan") || "null") || {
  task: "Literature review",
  minutes: 45,
  camera: true,
};
let data,
  synced,
  selected,
  previewError = "",
  page = "Focus",
  panel = "",
  compact = false,
  opened = 0;
let busy = false,
  alertTimer,
  floating,
  latestRequest = 0;
const popup = location.search.includes("mode=widget") && (window.opener || window.parent !== window);
document.body.classList.toggle("popup", !!popup);
const camera = new SessionCamera(
  (error) => {
    previewError = error;
    if (data.session) notify(error);
    render();
  },
  () => data.session,
);
const ai = assistant(command, () => data);

function notify(message) {
  if (dialog.open) dialog.append(notice);
  else document.body.append(notice);
  notice.textContent = message;
  clearTimeout(alertTimer);
  alertTimer = setTimeout(() => (notice.textContent = ""), 4000);
}
function savePlan() {
  localStorage.setItem("earth-plan", JSON.stringify(plan));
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
    <p>Camera stays on during pauses. Attune processes eye signals locally and records idle time only.
    No video, keystrokes or screen content is saved.</p>
    <p>Turn the camera off at any time. Device access is separate from study participation.</p>
    ${button("allow", "Allow & preview", "primary")}
    ${data.session ? "" : button("timer", "Timer only", "link")}${button("dismiss", "Cancel", "link")}`);
}
function navigate(next) {
  if (page === "Camera" && !data.session && next !== "Camera") camera.stop();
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
    const ms = s.status === "paused" ? s.active_ms : elapsed - s.paused_ms;
    const progress = Math.min(1, ms / s.target_ms);
    const orbit = root.querySelector(".orbit");
    if (orbit) {
      orbit.style.setProperty("--angle", 360 * progress - 90 + "deg");
      orbit.style.setProperty("--progress", progress);
      orbit.style.setProperty("--visible", progress ? 1 : 0);
    }
    const timer = root.querySelector(".timer");
    if (timer) {
      timer.textContent = time(Math.max(0, s.target_ms - ms));
      if (timer.textContent.length > 5) timer.style.fontSize = "clamp(18px,5vw,29px)";
    }
    const countdown = root.querySelector("#countdown");
    if (s.refocus && countdown) {
      const left = Math.max(0, s.refocus.until - elapsed);
      countdown.textContent = Math.ceil(left / 1000) + "s";
      countdown.style.setProperty("--left", left / 300 + "%");
      root.querySelector("#during").hidden = !left;
      root.querySelector("#after").hidden = !!left;
    }
  }
  const rest = root.querySelector("#rest");
  if (rest) rest.textContent = time(Math.max(0, data.break_ms - performance.now() + synced));
}

function render() {
  const previous = root.querySelector(".toggle .orbit");
  const before = previous?.getBoundingClientRect();
  const oldShip = previous && getComputedStyle(previous.querySelector(".flight")).transform;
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
    controls.innerHTML = `Demo · temporary data ${[1, 30, 120, 732, 960, 1680].map((n) => button("jump", "+" + time(n * 1000), "", `data-sec="${n}"`)).join("")}`;
    document.body.append(controls);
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
      for (const layer of orbit.querySelectorAll(".Night,.Dock,.Earth,.ring")) {
        const opacity = Number(getComputedStyle(layer).opacity);
        layer.animate([{ opacity: 1 - opacity }, { opacity }], { duration, easing });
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
    prev?.refocus?.until !== s?.refocus?.until ||
    data.camera !== next.camera ||
    !!data.break_ms !== !!next.break_ms ||
    data.history[0]?.note !== next.history[0]?.note ||
    data.history[0]?.session_id !== next.history[0]?.session_id;
  if (data?.camera && !next.camera && camera.stream) camera.stop();
  data = next;
  synced = performance.now();
  if (s && s.status !== "running" && !document.getElementById("assistant").hidden) ai.cancel();
  if (prev?.session_id !== s?.session_id || prev?.status !== s?.status) {
    dialog.close();
    panel = "";
    compact = false;
    page = "Focus";
  }
  if (prev && prev.session_id !== s?.session_id) {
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
      if (data.camera || camera.socket) navigate("Camera");
      else planCamera();
      break;
    case "allow":
      btn.disabled = true;
      btn.textContent = "Waiting…";
      await api.setEyeConsent(true, false);
      if (!dialog.open || !btn.isConnected) return;
      dialog.close();
      navigate("Camera");
      camera.start();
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
      await command("camera_off");
      navigate("Focus");
      notify("Camera off.");
      break;
    case "return":
      navigate("Focus");
      break;
    case "collapse":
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
      if (s.refocus) await command("exit_refocus");
      opened = Math.round(currentTime());
      panel = "mark";
      render();
      break;
    case "tag":
      panel = label;
      await command("mark", { label, opened_ms: opened });
      render();
      break;
    case "hide":
      panel = "";
      render();
      break;
    case "refocus":
      panel = "refocus";
      render();
      break;
    case "step":
      panel = "";
      if (label === "Custom…")
        promptText("One small step", "", (value) => command("refocus", { label: value }));
      else await command("refocus", { label });
      break;
    case "exit":
      panel = "";
      await command("exit_refocus");
      break;
    case "retry":
      await command("refocus", { label: s.refocus.label });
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

    case "review":
      selected = await apiRequest("/api/earth/review/" + btn.dataset.id);
      navigate("Review");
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
    case "jump":
      await command("advance", { ms: Number(btn.dataset.sec) * 1000 });
      break;
  }
}

document.addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-action]");
  if (!btn || btn.closest("#assistant")) return;
  if (btn.dataset.action === "dismiss") {
    dialog.close();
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
root.addEventListener("change", (e) => {
  if (e.target.id !== "task") return;
  if (e.target.value) {
    plan.task = e.target.value;
    savePlan();
  } else {
    e.target.selectedIndex = 0;
    promptText("Task name", "", (task) => {
      plan.task = task;
      savePlan();
    });
  }
});
window.addEventListener("pagehide", () => {
  camera.stop();
  ai.cancel();
});
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) sync().catch(() => camera.stop());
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
