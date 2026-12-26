import { button } from "./earthViews.js";
import { ICONS } from "./i18n.js";

const questions = [
  "Just before sending, how focused were you on your task?",
  "Just before sending, how mentally tired did you feel?",
  "How difficult was the task?",
];

export function assistant(command, state) {
  const panel = document.getElementById("assistant");
  let request = null;
  let wait = null;
  let current = 0;

  function cancel() {
    request?.abort();
    request = null;
    if (wait) command("cancel_wait", { wait_id: wait });
    wait = null;
    panel.hidden = true;
    panel.replaceChildren();
  }

  function open() {
    if (!panel.hidden) return;
    panel.hidden = false;
    panel.innerHTML = `<div class="pair"><h3>${state().demo ? "Example assistant" : "Local assistant · Ollama"}</h3>
       ${button("closeAI", ICONS.close, "round", 'aria-label="Cancel and close"')}</div>
       <form><input placeholder="Ask a question" aria-label="Message" required maxlength="4096"><button class="primary">Send</button></form>
       <section></section><output></output>`;
    const form = panel.querySelector("form");
    const area = panel.querySelector("section");
    const output = panel.querySelector("output");
    panel.querySelector(".round").onclick = cancel;

    async function show(number, count, id) {
      current = number;
      if (number > count) {
        area.textContent = "Waiting for AI…";
        return;
      }
      const rating =
        number === 2
          ? `<input type="range" aria-label="Mental fatigue" min="0" max="100" step="1">
          <div class="pair"><small>0 Not at all</small><b>—</b><small>Extreme 100</small></div>
          <button type="button" class="primary submit" disabled>Submit</button>`
          : `<div class="score pair">${Array.from({ length: number === 1 ? 6 : 7 }, (_, i) => button("value", i + 1)).join("")}</div>
         <div class="pair"><small>${number === 1 ? "On task" : "Very easy"}</small><small>${number === 1 ? "Off task" : "Very difficult"}</small></div>`;
      area.innerHTML = `<b class="right">Waiting for AI　/　${number} of ${count}</b>
        <h3>${questions[number - 1]}</h3>${rating}
        <div class="pair">${button("skipped", "Skip", "link")}${button("unsure", "Unsure", "link")}${button("dismiss", "Close", "link")}</div>`;
      const fields = { wait_id: id, question: number };
      const shown = command("shown", fields);
      let busy = false;
      async function submit(status, value) {
        if (busy || wait !== id) return;
        busy = true;
        await shown;
        if (wait !== id) return;
        if (status === "dismiss") {
          area.textContent = "Waiting for AI…";
          await command("dismiss", fields);
          return;
        }
        await command("answer", { ...fields, status, value });
        if (wait === id && current === number) show(number + 1, count, id);
      }
      const range = area.querySelector("input");
      if (range) {
        const choose = () => {
          area.querySelector(".pair b").textContent = range.value;
          area.querySelector(".submit").disabled = false;
        };
        range.oninput = range.onclick = choose;
        area.querySelector(".submit").onclick = () => submit("answered", Number(range.value));
      }
      for (const btn of area.querySelectorAll("[data-action]")) {
        btn.onclick = () =>
          btn.dataset.action === "value"
            ? submit("answered", Number(btn.textContent))
            : submit(btn.dataset.action);
      }
    }

    form.onsubmit = async (e) => {
      e.preventDefault();
      const input = form.querySelector("input");
      if (!input.value.trim() || request) return;
      const controller = new AbortController();
      request = controller;
      form.querySelector("button").disabled = true;
      area.textContent = "Connecting…";
      output.textContent = "";
      try {
        const result = await fetch("/api/earth/assistant", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({ prompt: input.value, session_id: state().session.session_id }),
        });
        if (!result.ok) throw Error();
        const reader = result.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        while (request === controller) {
          const { value, done } = await reader.read();
          if (done || request !== controller) break;
          buffer += value;
          const lines = buffer.split("\n");
          buffer = lines.pop();
          for (const line of lines) {
            if (controller !== request) return;
            const packet = JSON.parse(line);
            if (packet.wait_id) {
              wait = packet.wait_id;
              if (lines.length === 1) show(1, packet.count, wait);
            } else {
              wait = null;
              area.replaceChildren();
              output.textContent += packet.error || packet.text;
            }
          }
        }
      } catch {
        if (request === controller) output.textContent = "Could not connect to the local assistant.";
      } finally {
        if (request === controller) {
          area.replaceChildren();
          wait = null;
          request = null;
          form.querySelector("button").disabled = false;
        }
      }
    };
  }
  return { open, cancel };
}
