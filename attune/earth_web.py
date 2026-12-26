"""Local browser transports for Earth sessions, camera frames and assistant replies."""

import asyncio
import json
import os
from collections import deque

import aiohttp
import numpy as np
from aiohttp import web

from .idle import DesktopIdle
from .vision import EyeSignalEngine, cv2


class Camera:
    def __init__(self, earth):
        self.earth = earth
        self.participant = earth.participant()
        self.engine = EyeSignalEngine(require_both_eyes=True)
        self.idle = None
        self.live = self.ready = False
        self.last = None
        self.window = deque()
        self.started = earth.now()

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
        if session and not self.live:
            with earth.sql:
                earth.event("Camera on")
        self.live = True
        self.ready = tel["is_valid"] and tel["facing_screen"]
        interval = min(500, capture - (self.last if self.last is not None else self.started))
        self.last = capture
        self.window.append((capture, interval, self.ready, tel["is_closed"]))
        while self.window and self.window[0][0] <= capture - 60000:
            self.window.popleft()
        valid_ms = sum(min(dt, t - capture + 60000) for t, dt, valid, _ in self.window if valid)
        closed_ms = sum(
            min(dt, t - capture + 60000) for t, dt, valid, closed in self.window if valid and closed
        )
        perclos = 100 * closed_ms / valid_ms if valid_ms else None
        coverage = valid_ms / max(1, min(60000, capture - self.started))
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
                     perclos,coverage,idle_ms,interval_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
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
                    ),
                )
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
        result = earth.state()
        result["clock_ms"] = earth.now()
        return web.json_response(result)

    async def action(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        body = await request.json()
        if not isinstance(body, dict):
            raise TypeError("Expected an action.")
        earth.command(body)
        return await state(request)

    async def review(request):
        export = request.query.get("export") == "1"
        data = earth.review(request.match_info["sid"], export)
        headers = {"Content-Disposition": "attachment; filename=attune-session.json"} if export else {}
        return web.json_response(data, headers=headers)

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
                        earth.end_wait("reply_ready", wait)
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
    app.router.add_get("/api/earth/review/{sid}", review)
    app.router.add_get("/api/earth/video", video)
    app.router.add_post("/api/earth/assistant", assistant)
