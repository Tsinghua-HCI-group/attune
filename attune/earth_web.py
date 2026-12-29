"""Local browser transports for Earth sessions, camera frames and assistant replies."""

import asyncio
import json
import os
import tempfile
from statistics import median
from collections import deque

import aiohttp
import numpy as np
from aiohttp import web

from . import fatigue
from .earth_export import write_study_zip
from .idle import DesktopIdle
from .vision import EyeSignalEngine, cv2


class Camera:
    def __init__(self, earth):
        self.earth = earth
        self.participant = earth.participant()
        self.engine = EyeSignalEngine(require_both_eyes=True)
        self.idle = None
        self.live = self.ready = False
        self.socket = None
        self.calibrating = False
        self.calibration = None
        self.cal_message = ""
        if earth.current and earth.current.get("eye_open"):
            self.apply_range(earth.current["eye_open"], earth.current["eye_closed"])
        self.last = None
        self.window = deque()
        self.started = earth.now()

    def release(self):
        if self.socket is not None and not self.socket.closed:
            asyncio.create_task(self.socket.close(message=b"released"))

    def apply_range(self, opened, closed):
        self.calibration = {"eye_open": opened, "eye_closed": closed}
        threshold = opened - .8 * (opened - closed)
        self.engine.set_calibration(opened, threshold / opened)
        self.cal_message = "Personal range applied"

    def calibrate(self, capture, tel, start):
        # Preview only. Discard the transition frames between poses.
        if start and not self.calibrating:
            self.calibrating = True
            self.cal_start = capture
            self.opened, self.closed = [], []
        if not self.calibrating:
            return
        ms = capture - self.cal_start
        if self.ready:
            value = (tel["ear_left"] + tel["ear_right"]) / 2
            if 500 <= ms < 2500:
                self.opened.append(value)
            elif 3500 <= ms < 5500:
                self.closed.append(value)
        if ms < 2500:
            self.cal_message = "Look ahead with your eyes open"
        elif ms < 5500:
            self.cal_message = "Close both eyes for 3 seconds, then reopen"
        else:
            self.calibrating = False
            self.cal_message = "Range unclear. Retry or continue with the previous threshold."
            if len(self.opened) >= 5 and len(self.closed) >= 5:
                high, low = median(self.opened), median(self.closed)
                if 0 <= low < high and high - low >= .03:
                    self.apply_range(high, low)
            self.begin()
            self.ready = False
            self.opened.clear()
            self.closed.clear()

    def begin(self):
        self.engine.reset_buffer()
        self.window.clear()
        self.started = self.earth.now()
        self.last = None

    async def frame(self, packet, data):
        earth = self.earth
        earth.tick()
        session = earth.current
        if packet.get("session_id") != (session and session["session_id"]):
            return {"retry": True}
        now = earth.now()
        capture = min(now, max(self.started, int(packet["capture"])))
        if self.last is not None and capture <= self.last:
            return {"retry": True}
        paused = bool(session and session["status"] == "paused")
        transition = session.get("transition_ms", 0) if session else 0
        if session and session.get("transition_ms", 0) > capture - earth.origin:
            # The frame crossed a pause/resume boundary during transport.
            return {"retry": True}
        idle = None
        if session:
            if self.idle is None:
                self.idle = DesktopIdle()
            idle = self.idle.read(packet.get("idle_ms"))
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        tel = await asyncio.to_thread(self.engine.process_bgr_frame, frame, "earth", capture / 1000)
        earth.tick()
        if earth.camera is not self or session is not earth.current:
            # A preview frame might have finished processing after Continue.
            self.engine.reset_buffer()
            return {"retry": True}
        if session and not session.get("vision_algorithm"):
            with earth.sql:
                earth.sql.execute("UPDATE earth_sessions SET vision_algorithm=? WHERE session_id=?",
                                  (tel["algorithm"], session["session_id"]))
            session["vision_algorithm"] = tel["algorithm"]
        if session and not self.live:
            with earth.sql:
                earth.event("Camera on")
        self.live = True
        self.ready = tel["is_valid"] and tel["facing_screen"]
        previous = self.last if self.last is not None else self.started
        if session:
            previous = max(previous, earth.origin + transition)
        interval = max(0, min(500, capture - previous))
        self.last = capture
        if not session:
            self.calibrate(capture, tel, packet.get("calibrate"))
            if self.last is None:
                return {"retry": True}
        tel.update(session_id=session and session["session_id"], calibrating=self.calibrating, calibration_message=self.cal_message,
                   calibrated=bool(self.calibration))
        self.window.append((capture, interval, self.ready, tel["is_closed"]))
        while self.window and self.window[0][0] <= capture - 60000:
            self.window.popleft()
        valid_ms = sum(min(dt, t - capture + 60000) for t, dt, valid, _ in self.window if valid)
        closed_ms = sum(
            min(dt, t - capture + 60000) for t, dt, valid, closed in self.window if valid and closed
        )
        perclos = 100 * closed_ms / valid_ms if valid_ms else None
        coverage = valid_ms / 60000
        tel.update(
            perclos_60s=perclos,
            coverage=coverage,
            valid_frames=sum(row[2] for row in self.window) / len(self.window),
        )
        if session:
            missing = None if self.ready else "eyes_not_visible"
            with earth.sql:
                earth.sql.execute(
                    """INSERT INTO earth_eyes
                    (session_id,at_ms,paused,ear_left,ear_right,valid,missing,closed,
                     perclos,coverage,idle_ms,interval_ms,blink,long_closure,blink_rate_60s,closure_threshold)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        session["session_id"],
                        capture - earth.origin,
                        paused,
                        tel["ear_left"],
                        tel["ear_right"],
                        self.ready,
                        missing,
                        tel["is_closed"] if self.ready else None,
                        perclos,
                        coverage,
                        max(0, int(idle)) if idle is not None else None,
                        interval,
                        tel["blink_detected"] if self.ready else None,
                        tel["prolonged_closure_detected"] if self.ready else None,
                        tel["blink_rate_60s"],
                        tel["closure_threshold"],
                    ),
                )
                if transition == session.get("transition_ms", 0):
                    earth.adaptive.observe(capture - earth.origin, interval, self.ready, tel["is_closed"], paused,
                                           tel["blink_detected"], tel["algorithm"])
        return tel


async def assistant_tokens(prompt, sent):
    """Use a local Ollama model. Only numeric ratings and request times enter SQLite."""
    trace = aiohttp.TraceConfig()

    async def on_send(session, ctx, params):
        if params.method == "POST":
            await sent()

    trace.on_request_headers_sent.append(on_send)
    async with aiohttp.ClientSession(
        base_url="http://127.0.0.1:11434", trace_configs=[trace], timeout=aiohttp.ClientTimeout(total=180)
    ) as client:
        model = os.environ.get("ATTUNE_OLLAMA_MODEL")
        if not model:
            async with client.get("/api/tags", allow_redirects=False) as response:
                models = (await response.json())["models"]
                if not models:
                    raise ValueError("No local model installed.")
                model = models[0]["name"]
        async with client.post(
            "/api/chat",
            allow_redirects=False,
            json={"model": model, "stream": True, "messages": [{"role": "user", "content": prompt}]},
        ) as response:
            response.raise_for_status()
            async for line in response.content:
                packet = json.loads(line)
                if "error" in packet:
                    raise ValueError("Model error.")
                token = packet.get("message", {}).get("content")
                if token:
                    yield token


async def example_tokens(prompt, sent):
    await sent()
    await asyncio.sleep(12)
    yield "Example reply · Try writing one sentence that summarizes the main finding."


def install(app, earth):
    cameras = set()

    async def close_cameras(_):
        for socket in list(cameras):
            await socket.close()

    app.on_shutdown.append(close_cameras)

    async def state(request):
        client = request.headers.get("X-Attune-Client", "")[:100]
        if client and earth.current:
            earth.ema.presence(client, request.headers.get("X-Attune-View", ""))
        result = earth.state(client)
        result["clock_ms"] = earth.now()
        return web.json_response(result)

    async def action(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        body = await request.json()
        if not isinstance(body, dict):
            raise TypeError("Expected an action.")
        if str(body.get("action", "")).startswith("probe_"):
            body["client"] = request.headers.get("X-Attune-Client", "")[:100]
        if body.get("action") in ("probe_claim", "probe_shown"):
            view = request.headers.get("X-Attune-View")
            body["visible"] = view in ("visible","widget") and body.get("visible") is True
            body["widget"] = view == "widget"
        earth.command(body)
        return await state(request)

    async def review(request):
        export = request.query.get("export") == "1"
        data = earth.review(request.match_info["sid"], export)
        headers = {"Content-Disposition": "attachment; filename=attune-session.json"} if export else {}
        return web.json_response(data, headers=headers)

    async def fatigue_report(request):
        if earth.demo:
            raise web.HTTPForbidden(text="Demo data cannot be exported.")
        fmt = request.match_info["fmt"]
        sessions = fatigue.recent(earth)
        if not sessions:
            raise web.HTTPNotFound(text="Finish a session with a fatigue rating first.")
        if request.method == "HEAD":
            return web.Response(status=204, headers={"Cache-Control": "no-store"})
        if fmt == "html":
            return web.Response(text=fatigue.html_report(sessions), content_type="text/html",
                                headers={"Cache-Control": "no-store", "X-Frame-Options": "SAMEORIGIN"})
        body = await asyncio.to_thread(fatigue.render, sessions, "Recent sessions", fmt)
        return web.Response(body=body, content_type="image/png" if fmt == "png" else "application/pdf",
                            headers={"Cache-Control": "no-store",
                                     "Content-Disposition": f'attachment; filename="Attune-Fatigue.{fmt}"'})

    async def study_zip(request):
        if earth.demo:
            raise web.HTTPForbidden(text="Demo data cannot be exported.")
        code = earth.study_code()
        with tempfile.TemporaryFile() as file:
            await asyncio.to_thread(write_study_zip, earth.db.db_path, earth.participant(), code, file)
            size = file.tell()
            file.seek(0)
            response = web.StreamResponse(headers={
                "Content-Type": "application/zip", "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="Attune-{code}.zip"',
                "Content-Length": str(size),
            })
            await response.prepare(request)
            while chunk := await asyncio.to_thread(file.read, 256 * 1024):
                await response.write(chunk)
            await response.write_eof()
            return response

    async def video(request):
        if request.headers.get("Origin") != f"{request.scheme}://{request.host}":
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=10)
        await ws.prepare(request)
        if earth.camera or cv2 is None:
            await ws.send_json(
                {"error": "Camera already open." if earth.camera else "Install OpenCV for eye tracking."}
            )
            await ws.close()
            return ws
        participant = earth.db.get_participant(earth.participant())
        if not participant or not participant["eye_consent_granted"]:
            await ws.send_json({"error": "Allow local eye processing before preview."})
            await ws.close()
            return ws
        owner = Camera(earth)
        owner.socket = ws
        earth.camera = owner
        cameras.add(ws)
        try:
            await ws.send_json({"accepted": True, "clock_ms": earth.now()})
            async for message in ws:
                if earth.camera is not owner:
                    break
                if message.type != aiohttp.WSMsgType.TEXT:
                    break
                meta = json.loads(message.data)
                if meta.get("off"):
                    earth.disconnect("Camera off")
                    break
                frame = await ws.receive_bytes()
                if earth.camera is not owner:
                    break
                result = await owner.frame(meta, frame)
                if earth.camera is not owner:
                    break
                await ws.send_json(result)
        except (ConnectionResetError, TypeError, ValueError):
            pass
        finally:
            cameras.discard(ws)
            if owner.idle:
                owner.idle.close()
            if earth.camera is owner:
                owner.socket = None
                earth.disconnect("Camera disconnected")
            await ws.close()
        return ws

    async def assistant(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        data = await request.json()
        sid = data["session_id"]
        prompt = data["prompt"].strip()
        if (
            not prompt
            or not earth.current
            or earth.current["session_id"] != sid
            or earth.current["status"] != "running"
        ):
            raise ValueError("Send a question during a working session.")
        response = web.StreamResponse(
            headers={"Content-Type": "application/x-ndjson", "Cache-Control": "no-store"}
        )
        await response.prepare(request)

        async def send(**fields):
            await response.write((json.dumps(fields) + "\n").encode())

        wait = None
        answered = False
        source = example_tokens if earth.demo else assistant_tokens

        async def sent():
            nonlocal wait
            if not request.transport or request.transport.is_closing():
                raise ConnectionResetError()
            wait, count = earth.begin_wait(sid)
            await send(wait_id=wait, count=count)

        try:
            async for token in source(prompt, sent):
                if not answered:
                    earth.tick()
                    if not earth.current or earth.current["wait_id"] != wait:
                        break
                    with earth.sql:
                        earth.record_reply(wait)
                    answered = True
                await send(text=token)
            if not answered:
                await send(error="No reply received.")
        except ConnectionResetError:
            if wait:
                with earth.sql:
                    earth.end_wait("cancelled", wait)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError):
            await send(error="Local assistant unavailable. Start Ollama with an installed model and retry.")
        finally:
            if wait and not answered:
                with earth.sql:
                    earth.end_wait("failed", wait)
        return response

    app.router.add_get("/api/earth", state)
    app.router.add_post("/api/earth", action)
    app.router.add_get("/api/earth/study.zip", study_zip)
    app.router.add_get("/api/earth/fatigue.{fmt:pdf|png|html}", fatigue_report)
    app.router.add_get("/api/earth/review/{sid}", review)
    app.router.add_get("/api/earth/video", video)
    app.router.add_post("/api/earth/assistant", assistant)
