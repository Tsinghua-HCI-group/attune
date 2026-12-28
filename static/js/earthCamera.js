import { button, shell } from "./earthViews.js";
import { ICONS, escapeHtml } from "./i18n.js";

export function cameraPage(session, ownStream, live, error) {
  const status = error || (live && !ownStream ? "Camera open in another window." : "Opening camera…");
  const buttons = error ? button("retryCamera", "Retry") : "";
  return shell(
    "Camera",
    `<div class="columns preview">
    <div class="screen"><video autoplay muted playsinline></video><canvas></canvas>
      <small>${ICONS.camera} Preview</small><b id="visibility" role="status">${escapeHtml(status)}</b></div>
    <section class="card signals">
      <div class="pair"><h2>Eye signals</h2><small id="source"></small></div>
      <div class="pair"><div><small>EAR · Left</small><strong id="left">—</strong></div>
        <div><small>EAR · Right</small><strong id="right">—</strong></div></div>
      <canvas id="signal" width="620" height="140"></canvas>
      <div class="pair"><div><small>PERCLOS · 60s</small><strong id="perclos">—</strong></div>
        <div><small>Valid frames</small><strong id="valid">—</strong></div></div>
      <small id="blink">Blink rate · —</small>
      <small id="range" aria-live="polite">PERCLOS uses a default threshold.</small>
      ${!session && !error && ownStream ? button("calibrate", "Calibrate open & closed eyes (optional)", "link", "disabled") : ""}
    </section></div>
    <div class="pair card camera-controls"><div><h3>${session ? "Session camera" : "Check your position"}</h3>
      <p>${error ? "Check Camera in system privacy settings, then retry or use Timer only." : "Eye features and idle time only. No video or keys saved."}</p></div>
      ${buttons}
      ${
        session
          ? (live || ownStream ? button("off", "Turn off camera") : "") +
            button("stop", "End session") +
            button("return", "Return to work", "primary")
          : button("cancelCamera", "Cancel") +
            button("timer", "Timer only") +
            button("continue", "Continue", "primary", "disabled")
      }
    </div>`,
  );
}

export class SessionCamera {
  constructor(onError, session) {
    this.onError = onError;
    this.session = session;
    this.video = document.createElement("video");
    this.video.muted = true;
    this.video.playsInline = true;
    this.canvas = document.createElement("canvas");
    window.attuneDesktop?.onWidgetInput(() => {
      if (this.stream && this.session()) this.lastInput = performance.now();
    });
    for (const type of ["keydown", "pointermove", "pointerdown", "wheel"]) {
      window.addEventListener(
        type,
        () => {
          if (this.stream) this.lastInput = performance.now();
        },
        { passive: true },
      );
    }
  }

  resetPreview() {
    this.samples = [];
    this.latest = null;
    this.requestCalibration = false;
    if (this.stream) this.lastInput = performance.now();
  }

  calibrate() {
    if (!this.latest?.is_valid || this.session()) return;
    this.requestCalibration = true;
    document.querySelector('[data-action="calibrate"]').disabled = true;
    document.querySelector('[data-action="continue"]').disabled = true;
  }

  stop(disconnected = false) {
    const socket = this.socket;
    this.socket = null;
    clearTimeout(this.timer);
    clearTimeout(this.mutedTimeout);
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    this.video.srcObject = null;
    const preview = document.querySelector(".screen video");
    if (preview) preview.srcObject = null;
    if (this.permissions) this.permissions.onchange = null;
    this.permissions = null;
    if (!disconnected && socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ off: true }));
    socket?.close();
    this.resetPreview();
  }

  start() {
    if (this.socket) return;
    this.resetPreview();
    const socket = new WebSocket(`ws://${location.host}/api/earth/video`);
    this.socket = socket;
    const fail = (message) => {
      if (this.socket !== socket) return;
      this.stop(true);
      this.onError(message);
    };
    socket.onclose = (event) => {
      if (this.socket !== socket) return;
      if (event.reason === "released") return this.stop(true);
      fail(this.session() ? "Camera disconnected. Timer continues." : "Camera unavailable.");
    };
    socket.onmessage = async (e) => {
      if (this.socket !== socket) return;
      const result = JSON.parse(e.data);
      if (result.error) return fail(result.error);
      if (result.accepted) {
        this.clockOffset = result.clock_ms - performance.now();
        try {
          const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
          if (socket !== this.socket) {
            stream.getTracks().forEach((track) => track.stop());
            return;
          }
          this.stream = stream;
          this.lastInput = performance.now();
          const track = stream.getVideoTracks()[0];
          track.onmute = () => {
            if (this.socket !== socket) return;
            clearTimeout(this.mutedTimeout);
            this.mutedTimeout = setTimeout(() => fail("Camera interrupted. Check the device and retry."), 3000);
          };
          track.onunmute = () => {
            if (this.socket === socket) clearTimeout(this.mutedTimeout);
          };
          track.onended = () =>
            fail(this.session() ? "Camera disconnected. Timer continues." : "Camera disconnected.");
          navigator.permissions
            ?.query({ name: "camera" })
            .then((permission) => {
              if (socket !== this.socket) return;
              this.permissions = permission;
              permission.onchange = () => {
                if (permission.state !== "granted") fail("Camera access revoked.");
              };
            })
            .catch(() => {
              /* Track.onended covers browsers without camera permission queries. */
            });
          this.video.srcObject = stream;
          await this.video.play();
          if (this.socket !== socket) return;
          this.attach();
          this.lastFrame = performance.now();
        } catch (err) {
          const messages = { NotAllowedError: "Camera access denied.", NotFoundError: "No camera found." };
          return fail(messages[err.name] || "Could not open camera.");
        }
      } else if (!result.retry) {
        if (result.session_id !== (this.session()?.session_id ?? null)) {
          this.timer = setTimeout(() => this.capture(socket), 90);
          return;
        }
        this.latest = result;
        this.samples.push([result.ear_left, result.ear_right]);
        if (this.samples.length > 50) this.samples.shift();
        this.paint();
      }
      this.timer = setTimeout(() => this.capture(socket), 90);
    };
  }

  attach() {
    const video = document.querySelector(".screen video");
    if (video && this.stream) video.srcObject = this.stream;
    if (this.latest) this.paint();
  }

  capture(socket) {
    if (socket === this.socket && this.video.readyState < 2 && performance.now() - this.lastFrame > 5000) {
      this.stop(true);
      this.onError(this.session() ? "Camera interrupted. Timer continues." : "No video frames received.");
      return;
    }
    if (socket !== this.socket || this.video.readyState < 2 || this.stream?.getVideoTracks()[0]?.muted) {
      if (socket === this.socket) this.timer = setTimeout(() => this.capture(socket), 100);
      return;
    }
    const canvas = this.canvas;
    canvas.width = 480;
    canvas.height = Math.round((480 * this.video.videoHeight) / this.video.videoWidth);
    const now = performance.now();
    this.lastFrame = now;
    const packet = {
      calibrate: this.requestCalibration,
      session_id: this.session()?.session_id,
      capture: Math.round(now + this.clockOffset),
      idle_ms: Math.round(now - this.lastInput),
    };
    canvas.getContext("2d").drawImage(this.video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (socket !== this.socket || socket.readyState !== WebSocket.OPEN) return;
        if (!blob) {
          this.timer = setTimeout(() => this.capture(socket), 100);
          return;
        }
        if (packet.calibrate) this.requestCalibration = false;
        socket.send(JSON.stringify(packet));
        socket.send(blob);
      },
      "image/jpeg",
      0.84,
    );
  }

  paint() {
    const overlay = document.querySelector(".screen canvas");
    if (!overlay) return;
    const data = this.latest;
    const fill = (id, value) => (document.getElementById(id).textContent = value);
    const ready = data.is_valid && data.facing_screen;
    fill("visibility", ready ? "Both eyes in view" : "Face the camera and adjust your distance.");
    const proceed = document.querySelector('[data-action="continue"]');
    const calibrate = document.querySelector('[data-action="calibrate"]');
    if (proceed) proceed.disabled = !ready || data.calibrating || this.requestCalibration;
    if (calibrate) calibrate.disabled = proceed.disabled;
    const range = data.calibration_message || "Estimated PERCLOS · default threshold";
    if (document.getElementById("range").textContent !== range) fill("range", range);
    if (data.calibrating) fill("visibility", data.calibration_message);
    fill("left", data.ear_left?.toFixed(2) ?? "—");
    fill("right", data.ear_right?.toFixed(2) ?? "—");
    fill("perclos", data.perclos_60s == null ? "—" : data.perclos_60s.toFixed(1) + "%");
    fill("valid", Math.round(data.valid_frames * 100) + "%");
    fill("source", data.algorithm.startsWith("opencv") ? "OpenCV" : "MediaPipe");
    fill(
      "blink",
      `Blink rate · ${data.blink_rate_60s ?? "—"} / min　Coverage · ${Math.round(data.coverage * 100)}%`,
    );
    overlay.width = this.canvas.width;
    overlay.height = this.canvas.height;
    const ctx = overlay.getContext("2d");
    if (ready && data.overlay) {
      for (const eye of [data.overlay.left_eye, data.overlay.right_eye]) {
        ctx.beginPath();
        for (const [x, y] of eye) ctx.lineTo(x * overlay.width, y * overlay.height);
        ctx.closePath();
        ctx.strokeStyle = "white";
        ctx.stroke();
      }
    }
    const graph = document.getElementById("signal").getContext("2d");
    graph.clearRect(0, 0, 620, 140);
    this.samples.forEach((pair, i) =>
      pair.forEach((value, index) => {
        if (value === null) return;
        graph.fillStyle = index ? "#27be89" : "#0069d9";
        const y = 60 + index * 65 - Math.min(53, value * 140);
        const x = (50 - this.samples.length + i) * 12.5 + 4;
        const last = this.samples[i - 1]?.[index];
        if (last != null) {
          graph.beginPath();
          graph.strokeStyle = graph.fillStyle;
          graph.lineWidth = 2.5;
          graph.moveTo(x - 12.5, 60 + index * 65 - Math.min(53, last * 140));
          graph.lineTo(x, y);
          graph.stroke();
        }
        graph.fillRect(x - 1, y - 1, 3, 3);
      }),
    );
  }
}
