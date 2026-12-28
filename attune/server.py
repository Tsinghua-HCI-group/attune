"""Async HTTP + WebSocket local server for Attune (zero cloud dependency, privacy-first localhost)."""

from __future__ import annotations

import asyncio
import binascii
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional, Set

from aiohttp import WSMsgType, web

from . import __version__
from .analytics import (
    compute_mini_insights,
    compute_personal_fatigue_profile,
    compute_pilot_readiness,
    compute_study_overview,
)
from .codebook import build_research_zip_bytes
from .config import (
    ACTIVITIES,
    AGENT_STAGES,
    DEFAULT_DB_PATH,
    QUESTION_VERSION,
    SAMPLING_PRESETS,
    STATIC_DIR,
)
from .db import AttuneDB
from .demo_seed import seed_pilot_demo_data
from .scheduler import SessionManager
from .earth import Earth
from .earth_web import install as install_earth
from .vision import EyeSignalEngine

logger = logging.getLogger("attune.server")
ATTUNE_APP_KEY = web.AppKey("attune", "AttuneApp")
PARTICIPANT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


@web.middleware
async def attune_security_and_error_middleware(request: web.Request, handler):
    try:
        resp = await handler(request)
    except web.HTTPException:
        raise
    except (json.JSONDecodeError, ValueError, KeyError, TypeError, binascii.Error) as exc:
        resp = web.json_response({"error": f"Invalid request payload: {exc}"}, status=400)

    # Local privacy & browser hardening headers
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


async def _read_json_dict(request: web.Request, allow_empty: bool = False) -> Dict[str, Any]:
    raw = await request.text()
    if not raw.strip():
        if allow_empty:
            return {}
        raise ValueError("Empty JSON request body")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("JSON body must be an object")
    return data


class AttuneApp:
    """Binds DB, EyeSignalEngine, SessionManager, WebSocket fanout, and optional native webcam loop."""

    def __init__(
        self,
        db_path: Path | str = DEFAULT_DB_PATH,
        enable_native_camera: bool = False,
        tick_interval_sec: float = 1.0,
        earth_demo: bool = False,
    ) -> None:
        self.db = AttuneDB(db_path=db_path)
        self.earth = Earth(self.db, demo=earth_demo)
        settings = self.db.get_settings()
        self.vision = EyeSignalEngine(
            ear_baseline=settings.get("ear_default_baseline", 0.31),
            ear_closure_ratio=settings.get("ear_closure_ratio", 0.72),
            exclude_short_blinks=bool(settings.get("perclos_exclude_short_blinks", False)),
        )
        self._ws_clients: Set[web.WebSocketResponse] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self.enable_native_camera = enable_native_camera
        self.tick_interval_sec = tick_interval_sec
        self._started_at_s = time.time()
        self._bg_tasks: list[asyncio.Task] = []

        self.manager = SessionManager(
            db=self.db,
            vision=self.vision,
            on_event=self._on_manager_event,
        )

    def _on_manager_event(self, payload: Dict[str, Any]) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), self._loop)

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        if not self._ws_clients:
            return
        text = json.dumps(payload, ensure_ascii=False)
        dead = []
        for ws in list(self._ws_clients):
            try:
                await ws.send_str(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._ws_clients.discard(ws)

    async def _ticker_loop(self) -> None:
        try:
            while True:
                self.earth.tick()
                state = self.manager.tick()
                await self.broadcast({"type": "tick", "data": state})
                await asyncio.sleep(self.tick_interval_sec)
        except asyncio.CancelledError:
            pass

    async def _native_camera_loop(self) -> None:
        """Optional direct OpenCV webcam worker (for headless / native OS webcam mode without browser getUserMedia)."""
        try:
            import cv2  # type: ignore
        except Exception:
            logger.warning("OpenCV not available; native camera loop disabled.")
            return
        cap = None
        try:
            while True:
                settings = self.db.get_settings()
                want = (
                    settings.get("eye_signals_enabled", True)
                    and settings.get("camera_source") == "native"
                    and self.manager.is_camera_active()
                )
                if want:
                    if cap is None:
                        cap = cv2.VideoCapture(0)
                    ok, frame = cap.read() if cap and cap.isOpened() else (False, None)
                    if ok and frame is not None:
                        tel = await asyncio.to_thread(
                            self.vision.process_bgr_frame, frame, self.manager.camera_phase
                        )
                        self.manager.maybe_persist_eye_sample(tel)
                        await self.broadcast({"type": "telemetry", "data": tel})
                    await asyncio.sleep(0.1)
                else:
                    if cap is not None:
                        cap.release()
                        cap = None
                    await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            if cap is not None:
                cap.release()

    async def _on_startup(self, app: web.Application) -> None:
        self._loop = asyncio.get_running_loop()
        self._bg_tasks.append(asyncio.create_task(self._ticker_loop()))
        if self.enable_native_camera:
            self._bg_tasks.append(asyncio.create_task(self._native_camera_loop()))

    async def _on_cleanup(self, app: web.Application) -> None:
        for task in self._bg_tasks:
            task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
        for ws in list(self._ws_clients):
            await ws.close()
        self.earth.shutdown()
        self.db.close()

    def build_web_app(self) -> web.Application:
        app = web.Application(
            client_max_size=6 * 1024 * 1024,
            middlewares=[attune_security_and_error_middleware],
        )
        app.on_startup.append(self._on_startup)
        app.on_cleanup.append(self._on_cleanup)

        install_earth(app, self.earth)

        # API routes
        app.router.add_get("/api/health", self.handle_health)
        app.router.add_get("/api/diagnostics/health-deep", self.handle_health_deep)
        app.router.add_get("/api/bootstrap", self.handle_bootstrap)
        app.router.add_get("/api/settings", self.handle_get_settings)
        app.router.add_patch("/api/settings", self.handle_patch_settings)

        app.router.add_get("/api/session/state", self.handle_session_state)
        app.router.add_get("/api/session/debug-schedule", self.handle_debug_schedule)
        app.router.add_post("/api/session/start", self.handle_session_start)
        app.router.add_post("/api/session/pause", self.handle_session_pause)
        app.router.add_post("/api/session/resume", self.handle_session_resume)
        app.router.add_post("/api/session/end", self.handle_session_end)
        app.router.add_patch("/api/session/activity", self.handle_session_activity)
        app.router.add_patch("/api/session/bookmark", self.handle_session_bookmark)
        app.router.add_get("/api/sessions", self.handle_list_sessions)
        app.router.add_patch("/api/sessions/{session_id}/notes", self.handle_session_notes)

        app.router.add_post("/api/consent/eye", self.handle_eye_consent)

        app.router.add_get("/api/checkins", self.handle_list_checkins)
        app.router.add_post("/api/checkins/manual", self.handle_manual_checkin)
        app.router.add_post("/api/checkins/{checkin_id}/start", self.handle_checkin_start)
        app.router.add_post("/api/checkins/{checkin_id}/submit", self.handle_checkin_submit)
        app.router.add_post("/api/checkins/{checkin_id}/snooze", self.handle_checkin_snooze)
        app.router.add_post("/api/checkins/{checkin_id}/resume-snooze", self.handle_checkin_resume_snooze)

        app.router.add_get("/api/events/context", self.handle_list_context_events)
        app.router.add_post("/api/events/context", self.handle_post_context_event)

        app.router.add_get("/api/camera/telemetry", self.handle_camera_telemetry)
        app.router.add_post("/api/camera/frame", self.handle_camera_frame)
        app.router.add_post("/api/camera/preview", self.handle_camera_preview)
        app.router.add_post("/api/camera/calibrate", self.handle_camera_calibrate)

        app.router.add_get("/api/insights/mini", self.handle_mini_insights)
        app.router.add_get("/api/insights/profile", self.handle_personal_profile)
        app.router.add_get("/api/insights/study-overview", self.handle_study_overview)
        app.router.add_get("/api/insights/readiness", self.handle_pilot_readiness)

        app.router.add_get("/api/pvt", self.handle_list_pvt)
        app.router.add_post("/api/pvt", self.handle_create_pvt)

        app.router.add_post("/api/demo/seed", self.handle_seed_demo)
        app.router.add_delete("/api/demo/clear", self.handle_clear_demo)

        app.router.add_get("/api/export/csv/{table}", self.handle_export_csv)
        app.router.add_get("/api/export/json", self.handle_export_json)
        app.router.add_get("/api/export/bundle.zip", self.handle_export_zip)

        # WebSocket
        app.router.add_get("/ws", self.handle_ws)

        # Static frontend
        app.router.add_get("/", self.handle_index)
        app.router.add_static("/static", STATIC_DIR, show_index=False)
        return app

    # ---------------- Handlers ----------------

    async def handle_index(self, request: web.Request) -> web.StreamResponse:
        page = "index.html" if request.query.get("mode") == "studio" else "earth.html"
        return web.FileResponse(STATIC_DIR / page)

    async def handle_health(self, request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "version": __version__,
                "vision_algorithm": self.vision.algorithm,
                "question_version": QUESTION_VERSION,
                "timestamp_ms": int(time.time() * 1000),
            }
        )

    async def handle_health_deep(self, request: web.Request) -> web.Response:
        diag = self.db.get_diagnostics()
        return web.json_response(
            {
                "status": "ok" if diag["sqlite_integrity"] == "ok" else "degraded",
                "version": __version__,
                "uptime_sec": round(time.time() - self._started_at_s, 1),
                "ws_clients": len(self._ws_clients),
                "vision_algorithm": self.vision.algorithm,
                "active_session_id": self.manager.active_session_id,
                "database": diag,
            }
        )

    async def handle_bootstrap(self, request: web.Request) -> web.Response:
        settings = self.db.get_settings()
        return web.json_response(
            {
                "version": __version__,
                "question_version": QUESTION_VERSION,
                "activities": ACTIVITIES,
                "agent_stages": AGENT_STAGES,
                "sampling_presets": {k: v.to_dict() for k, v in SAMPLING_PRESETS.items()},
                "settings": settings,
                "participants": self.db.list_participants(),
                "state": self.manager.get_public_state(),
                "mini_insights": compute_mini_insights(self.db, participant_id=settings["participant_id"]),
            }
        )

    async def handle_get_settings(self, request: web.Request) -> web.Response:
        return web.json_response(self.db.get_settings())

    async def handle_patch_settings(self, request: web.Request) -> web.Response:
        patch = await _read_json_dict(request)
        if "participant_id" in patch:
            pid = str(patch["participant_id"]).strip()
            if not PARTICIPANT_ID_RE.match(pid):
                raise ValueError("participant_id must be 1-32 chars of letters, digits, '-' or '_'")
            patch["participant_id"] = pid
        if "q3_probability" in patch:
            q3p = float(patch["q3_probability"])
            if not 0.0 <= q3p <= 1.0:
                raise ValueError("q3_probability must be between 0.0 and 1.0")
            patch["q3_probability"] = q3p
        if "ear_closure_ratio" in patch:
            ratio = float(patch["ear_closure_ratio"])
            if not 0.40 <= ratio <= 0.95:
                raise ValueError("ear_closure_ratio must be between 0.40 and 0.95")
            patch["ear_closure_ratio"] = ratio
        updated = self.db.update_settings(patch)
        if "sampling_strategy" in patch and not self.manager.active_session_id:
            self.manager.sampling_strategy = updated["sampling_strategy"]
        if "ear_closure_ratio" in patch:
            self.vision.set_calibration(self.vision.ear_baseline, updated["ear_closure_ratio"])
        if "perclos_exclude_short_blinks" in patch:
            self.vision.exclude_short_blinks = bool(updated["perclos_exclude_short_blinks"])
        if "eye_signals_enabled" in patch:
            self.manager.handle_context_event(
                "camera_toggled", {"enabled": bool(updated["eye_signals_enabled"])}, allow_event_prompt=False
            )
            self.manager._recompute_camera_phase()
        await self.broadcast({"type": "settings_updated", "data": updated})
        await self.broadcast({"type": "session_updated", "data": self.manager.get_public_state()})
        return web.json_response(updated)

    async def handle_session_state(self, request: web.Request) -> web.Response:
        return web.json_response(self.manager.get_public_state())

    async def handle_debug_schedule(self, request: web.Request) -> web.Response:
        return web.json_response(self.manager.get_researcher_schedule_debug())

    async def handle_session_start(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request, allow_empty=True)
        state = self.manager.start_session(
            activity=body.get("activity", self.manager.activity),
            agent_stage=body.get("agent_stage", "none"),
            sampling_strategy=body.get("sampling_strategy"),
        )
        return web.json_response(state)

    async def handle_session_pause(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request, allow_empty=True)
        return web.json_response(
            self.manager.pause_session(
                reason=body.get("reason", "break"),
                resume_bookmark=body.get("resume_bookmark"),
            )
        )

    async def handle_session_bookmark(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request, allow_empty=True)
        return web.json_response(
            self.manager.update_resume_bookmark(
                resume_bookmark=body.get("resume_bookmark"),
                reason=body.get("reason"),
            )
        )

    async def handle_eye_consent(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request)
        granted = bool(body.get("granted", False))
        purge = bool(body.get("purge_eye_samples", False))
        if not granted:
            self.earth.disconnect("Camera permission revoked")
            if purge:
                with self.earth.sql:
                    pid = self.db.get_setting("participant_id")
                    self.earth.sql.execute("""UPDATE earth_sessions SET eye_open=NULL, eye_closed=NULL
                                              WHERE participant_id=?""", (pid,))
                    self.earth.sql.execute("""UPDATE earth_refocus SET baseline_pct=NULL,threshold_pct=NULL,
                        prior_pct=NULL,recent_pct=NULL WHERE session_id IN
                        (SELECT session_id FROM earth_sessions WHERE participant_id=?)""", (pid,))
                    self.earth.sql.execute("""UPDATE earth_probes SET baseline_pct=NULL,threshold_pct=NULL,
                        prior_pct=NULL,recent_pct=NULL,prior_valid_ms=NULL,recent_valid_ms=NULL,
                        window_start_ms=NULL,window_end_ms=NULL,loss_start_ms=NULL,return_ms=NULL,
                        blink_rate=NULL,prior_blink_rate=NULL,blink_threshold=NULL,blink_baseline=NULL
                        WHERE session_id IN (SELECT session_id FROM earth_sessions WHERE participant_id=?)""", (pid,))
                    self.earth.sql.execute("DELETE FROM earth_blink_baseline WHERE participant_id=?", (pid,))
                    self.earth.ema.cancel()
                    self.earth.adaptive.profile = None
                    if self.earth.current and self.earth.participant() == pid:
                        self.earth.current.update(eye_open=None, eye_closed=None)
                    self.earth.sql.execute("""DELETE FROM earth_eyes WHERE session_id IN
                        (SELECT session_id FROM earth_sessions WHERE participant_id=?)""",
                        (self.db.get_setting("participant_id"),))
        res = self.manager.set_eye_consent(granted=granted, purge_eye_samples=purge)
        return web.json_response(res)

    async def handle_session_resume(self, request: web.Request) -> web.Response:
        return web.json_response(self.manager.resume_session())

    async def handle_session_end(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request, allow_empty=True)
        create_anchor = bool(body.get("create_end_anchor", True))
        return web.json_response(self.manager.end_session(create_end_anchor=create_anchor))

    async def handle_session_activity(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request)
        return web.json_response(
            self.manager.set_activity(
                activity=body.get("activity", self.manager.activity),
                agent_stage=body.get("agent_stage"),
            )
        )

    async def handle_list_sessions(self, request: web.Request) -> web.Response:
        pid = request.query.get("participant_id")
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        return web.json_response({"sessions": self.db.list_sessions(participant_id=pid, include_demo=include_demo)})

    async def handle_session_notes(self, request: web.Request) -> web.Response:
        sid = request.match_info["session_id"]
        body = await _read_json_dict(request)
        notes = str(body.get("notes", ""))[:500]
        updated = self.db.update_session(sid, notes=notes)
        if not updated:
            return web.json_response({"error": "Session not found"}, status=404)
        return web.json_response({"session": updated})

    async def handle_list_checkins(self, request: web.Request) -> web.Response:
        pid = request.query.get("participant_id")
        sid = request.query.get("session_id")
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        return web.json_response(
            {"checkins": self.db.list_checkins(participant_id=pid, session_id=sid, include_demo=include_demo)}
        )

    async def handle_manual_checkin(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request, allow_empty=True)
        if not self.manager.active_session_id:
            return web.json_response({"error": "No active work session. Start a session first."}, status=400)
        chk = self.manager.trigger_manual_checkin(
            trigger_type=body.get("trigger_type", "self_initiated"),
            force_q3=body.get("force_q3"),
            reverse_feedback=bool(body.get("reverse_feedback", False)),
        )
        return web.json_response({"checkin": chk})

    async def handle_checkin_start(self, request: web.Request) -> web.Response:
        cid = request.match_info["checkin_id"]
        chk = self.manager.start_answering_checkin(cid)
        if not chk:
            return web.json_response({"error": "Check-in not found"}, status=404)
        return web.json_response({"checkin": chk})

    async def handle_checkin_submit(self, request: web.Request) -> web.Response:
        cid = request.match_info["checkin_id"]
        body = await _read_json_dict(request)
        chk = self.manager.submit_checkin(cid, body)
        if not chk:
            return web.json_response({"error": "Check-in not found"}, status=404)
        return web.json_response({"checkin": chk, "state": self.manager.get_public_state()})

    async def handle_checkin_snooze(self, request: web.Request) -> web.Response:
        cid = request.match_info["checkin_id"]
        body = await _read_json_dict(request, allow_empty=True)
        snooze_sec = max(10, min(900, int(body.get("snooze_sec", 300))))
        chk = self.manager.snooze_checkin(cid, snooze_sec=snooze_sec)
        if not chk:
            return web.json_response({"error": "Active check-in not found"}, status=404)
        return web.json_response({"checkin": chk, "state": self.manager.get_public_state()})

    async def handle_checkin_resume_snooze(self, request: web.Request) -> web.Response:
        cid = request.match_info["checkin_id"]
        chk = self.manager.resume_snoozed_checkin(cid)
        if not chk:
            return web.json_response({"error": "Snoozed check-in not found"}, status=404)
        return web.json_response({"checkin": chk, "state": self.manager.get_public_state()})

    async def handle_list_context_events(self, request: web.Request) -> web.Response:
        sid = request.query.get("session_id")
        pid = request.query.get("participant_id")
        return web.json_response({"events": self.db.list_context_events(session_id=sid, participant_id=pid)})

    async def handle_post_context_event(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request)
        event_type = str(body.get("event_type", "custom"))[:64]
        res = self.manager.handle_context_event(
            event_type=event_type,
            payload=body.get("payload") or {},
            allow_event_prompt=bool(body.get("allow_event_prompt", False)),
        )
        return web.json_response(res)

    async def handle_camera_telemetry(self, request: web.Request) -> web.Response:
        return web.json_response(self.vision.get_latest_telemetry())

    async def handle_camera_frame(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request)
        image_b64 = body.get("image")
        if not image_b64:
            return web.json_response({"error": "Missing image field"}, status=400)
        tel = await asyncio.to_thread(self.vision.process_jpeg_base64, image_b64, self.manager.camera_phase)
        self._handle_calibration_completion(tel)
        self.manager.maybe_persist_eye_sample(tel)
        return web.json_response(tel)

    async def handle_camera_preview(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request)
        state = self.manager.set_preview_camera(bool(body.get("enabled", False)))
        await self.broadcast({"type": "session_updated", "data": state})
        return web.json_response(state)

    async def handle_camera_calibrate(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request, allow_empty=True)
        dur = max(1.0, min(10.0, float(body.get("duration_sec", 3.0))))
        res = self.vision.start_calibration(duration_sec=dur)
        self.manager.handle_context_event("calibration", {"duration_sec": dur})
        return web.json_response(res)

    def _handle_calibration_completion(self, tel: Dict[str, Any]) -> None:
        meta = tel.get("calibration_completed")
        if meta:
            pid = self.manager._session_pid()
            self.db.update_participant_calibration(
                participant_id=pid,
                ear_baseline=meta["ear_baseline"],
                ear_closure_threshold=meta["closure_threshold"],
                meta=meta,
            )

    async def handle_mini_insights(self, request: web.Request) -> web.Response:
        pid = request.query.get("participant_id") or self.db.get_setting("participant_id", "P01")
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        return web.json_response(compute_mini_insights(self.db, participant_id=pid, include_demo=include_demo))

    async def handle_personal_profile(self, request: web.Request) -> web.Response:
        pid = request.query.get("participant_id") or self.db.get_setting("participant_id", "P01")
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        return web.json_response(compute_personal_fatigue_profile(self.db, participant_id=pid, include_demo=include_demo))

    async def handle_study_overview(self, request: web.Request) -> web.Response:
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        return web.json_response(compute_study_overview(self.db, include_demo=include_demo))

    async def handle_pilot_readiness(self, request: web.Request) -> web.Response:
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        return web.json_response(compute_pilot_readiness(self.db, include_demo=include_demo))

    async def handle_list_pvt(self, request: web.Request) -> web.Response:
        pid = request.query.get("participant_id")
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        return web.json_response({"pvt_runs": self.db.list_pvt_runs(participant_id=pid, include_demo=include_demo)})

    async def handle_create_pvt(self, request: web.Request) -> web.Response:
        body = await _read_json_dict(request)
        if "started_at" not in body or "ended_at" not in body or "duration_sec" not in body:
            raise ValueError("PVT run requires started_at, ended_at, and duration_sec")
        pid = body.get("participant_id") or self.db.get_setting("participant_id", "P01")
        run = self.db.create_pvt_run(
            participant_id=pid,
            session_id=body.get("session_id") or self.manager.active_session_id,
            mode=body.get("mode", "standard_3m"),
            started_at=body["started_at"],
            ended_at=body["ended_at"],
            duration_sec=float(body["duration_sec"]),
            trials=body.get("trials") or [],
        )
        return web.json_response({"pvt_run": run})

    async def handle_seed_demo(self, request: web.Request) -> web.Response:
        res = seed_pilot_demo_data(self.db)
        await self.broadcast({"type": "demo_updated", "data": res})
        return web.json_response({"seeded": res})

    async def handle_clear_demo(self, request: web.Request) -> web.Response:
        res = self.db.clear_demo_data()
        await self.broadcast({"type": "demo_updated", "data": res})
        return web.json_response({"cleared": res})

    async def handle_export_csv(self, request: web.Request) -> web.Response:
        table = request.match_info["table"]
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        try:
            csv_text = self.db.export_table_csv(table, include_demo=include_demo)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.Response(
            text=csv_text,
            content_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="attune_{table}.csv"'},
        )

    async def handle_export_json(self, request: web.Request) -> web.Response:
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        data = self.db.export_all_json(include_demo=include_demo)
        return web.Response(
            text=json.dumps(data, ensure_ascii=False, indent=2),
            content_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="attune_study_export.json"'},
        )

    async def handle_export_zip(self, request: web.Request) -> web.Response:
        include_demo = request.query.get("include_demo", "true").lower() != "false"
        payload = build_research_zip_bytes(self.db, include_demo=include_demo)
        return web.Response(
            body=payload,
            content_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="attune_research_bundle.zip"'},
        )

    async def handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)
        self._ws_clients.add(ws)
        try:
            await ws.send_str(json.dumps({"type": "state", "data": self.manager.get_public_state()}))
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        pkt = json.loads(msg.data)
                    except Exception:
                        continue
                    mtype = pkt.get("type")
                    if mtype == "camera_frame" and pkt.get("image"):
                        tel = await asyncio.to_thread(
                            self.vision.process_jpeg_base64, pkt["image"], self.manager.camera_phase
                        )
                        self._handle_calibration_completion(tel)
                        self.manager.maybe_persist_eye_sample(tel)
                        await ws.send_str(json.dumps({"type": "telemetry", "data": tel}))
                    elif mtype == "ping":
                        await ws.send_str(json.dumps({"type": "pong", "ts": int(time.time() * 1000)}))
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            self._ws_clients.discard(ws)
        return ws


def create_app(
    db_path: Path | str = DEFAULT_DB_PATH,
    enable_native_camera: bool = False,
    tick_interval_sec: float = 1.0,
    earth_demo: bool = False,
) -> web.Application:
    attune_app = AttuneApp(
        db_path=db_path,
        enable_native_camera=enable_native_camera,
        tick_interval_sec=tick_interval_sec,
        earth_demo=earth_demo,
    )
    web_app = attune_app.build_web_app()
    web_app[ATTUNE_APP_KEY] = attune_app
    return web_app
