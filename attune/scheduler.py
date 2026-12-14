"""Session lifecycle, stratified EMA scheduler, and synchronized camera phase state machine."""

from __future__ import annotations

from datetime import datetime, timezone
import random
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .config import SAMPLING_PRESETS, SamplingPreset
from .db import AttuneDB, epoch_ms, utc_now_iso
from .vision import EyeSignalEngine


class SessionManager:
    """Orchestrates active work session timing, randomized EMA check-ins, and camera sync.

    Key methodological invariants:
    1. Stratified pilot sampling: 1 randomized check-in in each of 0-25, 50-75, 95-120 min windows
       (earliest window 1 prompt >= 3 min so the 180s pre-prompt camera window always fits).
    2. Never expose upcoming prompt countdown or exact scheduled time to the participant UI
       (anticipating probes alters mind-wandering and task performance; ref [9]).
    3. Camera sync around prompt T:
       - [T - 180s, T - 120s): reserve_60s (camera ON for stabilization)
       - [T - 120s, T): primary_120s (camera ON for main eye feature window)
       - T: prompt fires -> camera immediately OFF (await_response)
       - Answer starts -> optional exploratory camera ON (answer_exploratory)
    4. Response timing validity:
       - Allow 15 min before expiry (status='expired', never imputed).
       - Primary analysis flag within_5min_primary=1 if answered/started within 5 min.
    """

    def __init__(
        self,
        db: AttuneDB,
        vision: EyeSignalEngine,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        rng: Optional[random.Random] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.db = db
        self.vision = vision
        self.on_event = on_event
        self.rng = rng or random.Random()
        self.clock = clock
        self._lock = threading.RLock()

        # In-memory runtime tracking for active session
        self.active_session_id: Optional[str] = None
        self.active_participant_id: Optional[str] = None
        self.status: str = "idle"  # idle | running | paused
        self.activity: str = "research_writing"
        self.agent_stage: str = "none"
        self.sampling_strategy: str = "pilot_3_window"
        self.active_elapsed_sec: float = 0.0
        self.paused_elapsed_sec: float = 0.0
        self.breaks_count: int = 0
        self.last_resume_bookmark: Optional[str] = None
        self.last_pause_reason: Optional[str] = None
        self._last_tick_s: Optional[float] = None
        self._last_db_flush_s: float = 0.0

        # Scheduled prompts: list of dicts {index, trigger_type, target_elapsed_sec, fired, window_label}
        self._schedule: List[Dict[str, Any]] = []
        self.active_checkin: Optional[Dict[str, Any]] = None
        self._snooze_until_s: Optional[float] = None
        self._snoozed_checkin_id: Optional[str] = None
        self._last_event_prompt_elapsed_sec: float = -99999.0
        self._prompt_history_elapsed_sec: List[float] = []
        self._answer_cam_start_s: Optional[float] = None

        # Camera preview override (user explicitly inspecting Live Camera HUD)
        self.preview_camera_requested: bool = False
        self.camera_phase: str = "off"  # off | standby | reserve_60s | primary_120s | await_response | answer_exploratory | live_preview
        self._last_persisted_eye_s: float = 0.0

        # Restore active session if server restarted mid-session
        self._restore_if_active()

    def _emit(self, event_type: str, data: Dict[str, Any]) -> None:
        if self.on_event:
            try:
                self.on_event({"type": event_type, "data": data, "timestamp_ms": epoch_ms()})
            except Exception:
                pass

    def _get_preset(self, strategy_id: Optional[str] = None) -> SamplingPreset:
        sid = strategy_id or self.sampling_strategy
        return SAMPLING_PRESETS.get(sid, SAMPLING_PRESETS["pilot_3_window"])

    def _restore_if_active(self) -> None:
        ses = self.db.get_active_session()
        if not ses:
            return
        self.active_session_id = ses["session_id"]
        self.active_participant_id = ses["participant_id"]
        self.status = ses["status"]
        self.activity = ses["current_activity"]
        self.agent_stage = ses.get("agent_stage") or "none"
        self.sampling_strategy = ses["sampling_strategy"]
        self.active_elapsed_sec = float(ses["active_duration_sec"] or 0.0)
        self.paused_elapsed_sec = float(ses["paused_duration_sec"] or 0.0)
        self.breaks_count = int(ses.get("breaks_count") or 0)
        self.last_resume_bookmark = ses.get("last_resume_bookmark")
        self.last_pause_reason = ses.get("last_pause_reason")
        self._schedule = ses.get("scheduled_windows") or []
        self._last_tick_s = self.clock()
        self._last_db_flush_s = self.clock()

        # Restore any pending/answering/snoozed check-in (including wake timer if snoozed)
        pending = [
            c
            for c in self.db.list_checkins(session_id=ses["session_id"])
            if c["status"] in ("pending", "answering", "snoozed")
        ]
        if pending:
            self.active_checkin = pending[-1]
            if self.active_checkin["status"] == "snoozed":
                self._snoozed_checkin_id = self.active_checkin["checkin_id"]
                last_snz = self.active_checkin.get("last_snoozed_at")
                if last_snz:
                    from datetime import datetime

                    try:
                        snz_epoch = datetime.fromisoformat(last_snz.replace("Z", "+00:00")).timestamp()
                        self._snooze_until_s = snz_epoch + 300.0
                    except Exception:
                        self._snooze_until_s = self.clock() + 300.0
                else:
                    self._snooze_until_s = self.clock() + 300.0
        self._recompute_camera_phase()

    def _generate_schedule(self, preset: SamplingPreset) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        if preset.mode == "stratified_windows":
            for idx, (win_start, win_end, min_offset) in enumerate(preset.windows, start=1):
                low = max(win_start, min_offset, preset.pre_prompt_total_sec)
                high = max(low, win_end)
                target = int(self.rng.randint(low, high))
                items.append(
                    {
                        "index": idx,
                        "trigger_type": f"scheduled_w{idx}",
                        "window_start_sec": win_start,
                        "window_end_sec": win_end,
                        "target_elapsed_sec": target,
                        "fired": False,
                    }
                )
        else:
            # Generate first 6 random interval checkpoints (covers ~2.5-3 hours of continuous work)
            cursor = 0
            lo, hi = preset.interval_range_sec
            for idx in range(1, 7):
                step = self.rng.randint(lo, hi)
                cursor = max(cursor + step, preset.pre_prompt_total_sec)
                items.append(
                    {
                        "index": idx,
                        "trigger_type": "random",
                        "window_start_sec": max(0, cursor - 180),
                        "window_end_sec": cursor + 180,
                        "target_elapsed_sec": cursor,
                        "fired": False,
                    }
                )
        return items

    def _extend_random_schedule_if_needed(self, preset: SamplingPreset) -> None:
        """Keep extending random-interval checkpoints during long (>2.5h) work sessions."""
        if preset.mode != "random_interval":
            return
        unfired = [i for i in self._schedule if not i["fired"]]
        if len(unfired) >= 2:
            return
        cursor = max(
            [self.active_elapsed_sec] + [float(i["target_elapsed_sec"]) for i in self._schedule]
        )
        lo, hi = preset.interval_range_sec
        next_idx = len(self._schedule) + 1
        for _ in range(3):
            step = self.rng.randint(lo, hi)
            cursor = max(cursor + step, preset.pre_prompt_total_sec)
            self._schedule.append(
                {
                    "index": next_idx,
                    "trigger_type": "random",
                    "window_start_sec": max(0, int(cursor) - 180),
                    "window_end_sec": int(cursor) + 180,
                    "target_elapsed_sec": int(cursor),
                    "fired": False,
                }
            )
            next_idx += 1

    def _session_pid(self) -> str:
        """Always attribute active session events/check-ins/eye samples to the session's owning participant."""
        return self.active_participant_id or self.db.get_setting("participant_id", "P01")

    def _has_eye_consent(self, participant_id: Optional[str] = None) -> bool:
        pid = participant_id or self._session_pid()
        p = self.db.get_participant(pid)
        return bool(p and p.get("eye_consent_granted"))

    def set_eye_consent(
        self,
        granted: bool,
        purge_eye_samples: bool = False,
        participant_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            pid = participant_id or self.db.get_setting("participant_id", "P01")
            res = self.db.set_participant_eye_consent(pid, granted=granted, purge_eye_samples=purge_eye_samples)
            self.db.add_context_event(
                participant_id=pid,
                session_id=self.active_session_id if pid == self.active_participant_id else None,
                elapsed_work_sec=self.active_elapsed_sec if pid == self.active_participant_id else 0.0,
                event_type="eye_consent_granted" if granted else "eye_consent_revoked",
                payload={"purged_eye_samples": res.get("purged_eye_samples", 0)},
            )
            if not granted and pid == self._session_pid():
                self.preview_camera_requested = False
                self.vision.reset_buffer()
            self._recompute_camera_phase()
            state = self.get_public_state()
            self._emit("session_updated", state)
            return {"participant": res, "state": state}

    # ---------------- Session Controls ----------------

    def start_session(
        self,
        activity: str = "research_writing",
        agent_stage: str = "none",
        sampling_strategy: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if self.active_session_id and self.status in ("running", "paused"):
                self.end_session(create_end_anchor=False)

            settings = self.db.get_settings()
            pid = settings["participant_id"]
            strat = sampling_strategy or settings["sampling_strategy"]
            preset = self._get_preset(strat)

            # Sync participant calibration to vision engine if available
            participants = {p["participant_id"]: p for p in self.db.list_participants()}
            p_row = participants.get(pid)
            if p_row and p_row.get("ear_baseline"):
                self.vision.set_calibration(
                    ear_baseline=p_row["ear_baseline"],
                    ear_closure_ratio=settings.get("ear_closure_ratio", 0.72),
                )
            else:
                self.vision.set_calibration(
                    ear_baseline=settings.get("ear_default_baseline", 0.31),
                    ear_closure_ratio=settings.get("ear_closure_ratio", 0.72),
                )
            self.vision.exclude_short_blinks = bool(settings.get("perclos_exclude_short_blinks", False))
            self.vision.reset_buffer()

            schedule = self._generate_schedule(preset)
            ses = self.db.create_session(
                participant_id=pid,
                activity_initial=activity,
                sampling_strategy=strat,
                scheduled_windows=schedule,
                agent_stage=agent_stage,
            )
            self.active_session_id = ses["session_id"]
            self.active_participant_id = pid
            self.status = "running"
            self.activity = activity
            self.agent_stage = agent_stage
            self.sampling_strategy = strat
            self.active_elapsed_sec = 0.0
            self.paused_elapsed_sec = 0.0
            self.breaks_count = 0
            self.last_resume_bookmark = None
            self.last_pause_reason = None
            self._schedule = schedule
            self.active_checkin = None
            self._snooze_until_s = None
            self._snoozed_checkin_id = None
            self._last_event_prompt_elapsed_sec = -99999.0
            self._prompt_history_elapsed_sec = []
            self._answer_cam_start_s = None
            self._last_tick_s = self.clock()
            self._last_db_flush_s = self.clock()

            self.db.add_context_event(
                participant_id=pid,
                session_id=self.active_session_id,
                elapsed_work_sec=0.0,
                event_type="session_start",
                payload={"activity": activity, "agent_stage": agent_stage, "sampling_strategy": strat},
            )

            # Optional start-of-session Q2 ("Right now") baseline anchor (Questionnaire PDF p.3)
            if settings.get("start_end_anchors_enabled", True):
                self.active_checkin = self.db.create_checkin(
                    session_id=self.active_session_id,
                    participant_id=pid,
                    trigger_type="start_anchor",
                    elapsed_work_sec=0.0,
                    activity_at_prompt=activity,
                    agent_stage=agent_stage,
                    fatigue_frame="right_now",
                    show_q1=False,
                    show_q2=True,
                    show_q3=False,
                    show_sleepiness=False,
                    prompt_ms=int(self.clock() * 1000),
                )

            self._recompute_camera_phase()
            state = self.get_public_state()
            self._emit("session_updated", state)
            if self.active_checkin:
                self._emit("checkin_prompt", self.active_checkin)
            return state

    def pause_session(self, reason: str = "break", resume_bookmark: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if not self.active_session_id or self.status != "running":
                return self.get_public_state()
            self._advance_clock()
            self.status = "paused"
            self.breaks_count += 1
            self.last_pause_reason = reason or "break"
            if resume_bookmark is not None:
                self.last_resume_bookmark = resume_bookmark.strip() or None
            self.db.update_session(
                self.active_session_id,
                status="paused",
                active_duration_sec=round(self.active_elapsed_sec, 2),
                paused_duration_sec=round(self.paused_elapsed_sec, 2),
                breaks_count=self.breaks_count,
                last_pause_reason=self.last_pause_reason,
                last_resume_bookmark=self.last_resume_bookmark,
            )
            pid = self._session_pid()
            self.db.add_context_event(
                participant_id=pid,
                session_id=self.active_session_id,
                elapsed_work_sec=self.active_elapsed_sec,
                event_type="break_start" if self.last_pause_reason == "break" else "session_pause",
                payload={
                    "activity": self.activity,
                    "reason": self.last_pause_reason,
                    "has_resume_bookmark": bool(self.last_resume_bookmark),
                },
            )
            self._recompute_camera_phase()
            state = self.get_public_state()
            self._emit("session_updated", state)
            return state

    def update_resume_bookmark(self, resume_bookmark: Optional[str], reason: Optional[str] = None) -> Dict[str, Any]:
        """Save or clear an optional 1-line return-to-task bookmark to reduce post-break resumption friction."""
        with self._lock:
            if not self.active_session_id:
                return self.get_public_state()
            cleaned = (resume_bookmark or "").strip() or None
            self.last_resume_bookmark = cleaned
            if reason is not None:
                self.last_pause_reason = reason
            self.db.update_session(
                self.active_session_id,
                last_resume_bookmark=self.last_resume_bookmark,
                last_pause_reason=self.last_pause_reason,
            )
            state = self.get_public_state()
            self._emit("session_updated", state)
            return state

    def resume_session(self) -> Dict[str, Any]:
        with self._lock:
            if not self.active_session_id or self.status != "paused":
                return self.get_public_state()
            self._advance_clock()
            self.status = "running"
            self.db.update_session(
                self.active_session_id,
                status="running",
                active_duration_sec=round(self.active_elapsed_sec, 2),
                paused_duration_sec=round(self.paused_elapsed_sec, 2),
            )
            pid = self._session_pid()
            self.db.add_context_event(
                participant_id=pid,
                session_id=self.active_session_id,
                elapsed_work_sec=self.active_elapsed_sec,
                event_type="break_end" if self.last_pause_reason == "break" else "session_resume",
                payload={
                    "activity": self.activity,
                    "paused_total_sec": round(self.paused_elapsed_sec, 1),
                    "reason": self.last_pause_reason,
                },
            )
            self._recompute_camera_phase()
            state = self.get_public_state()
            self._emit("session_updated", state)
            return state

    def end_session(self, create_end_anchor: bool = True) -> Dict[str, Any]:
        with self._lock:
            if not self.active_session_id:
                return self.get_public_state()
            self._advance_clock()
            sid = self.active_session_id
            elapsed = self.active_elapsed_sec
            paused = self.paused_elapsed_sec
            settings = self.db.get_settings()
            pid = self._session_pid()

            # Retain completed samples; close any unsubmitted pending/snoozed/answering prompt cleanly
            if self.active_checkin and self.active_checkin["status"] in ("pending", "snoozed", "answering"):
                self.db.submit_checkin(self.active_checkin["checkin_id"], {"status": "skipped"})

            self.db.update_session(
                sid,
                status="ended",
                ended_at=utc_now_iso(),
                ended_ms=epoch_ms(),
                active_duration_sec=round(elapsed, 2),
                paused_duration_sec=round(paused, 2),
                scheduled_windows=self._schedule,
            )
            self.db.add_context_event(
                participant_id=pid,
                session_id=sid,
                elapsed_work_sec=elapsed,
                event_type="session_end",
                payload={"active_duration_sec": round(elapsed, 2), "paused_duration_sec": round(paused, 2)},
            )

            end_anchor_checkin = None
            if create_end_anchor and settings.get("start_end_anchors_enabled", True) and elapsed >= 10.0:
                end_anchor_checkin = self.db.create_checkin(
                    session_id=sid,
                    participant_id=pid,
                    trigger_type="end_anchor",
                    elapsed_work_sec=elapsed,
                    activity_at_prompt=self.activity,
                    agent_stage=self.agent_stage,
                    fatigue_frame="right_now",
                    show_q1=False,
                    show_q2=True,
                    show_q3=False,
                    show_sleepiness=False,
                    prompt_ms=int(self.clock() * 1000),
                )

            self.active_session_id = None
            self.active_participant_id = None
            self.status = "idle"
            self.active_elapsed_sec = 0.0
            self.paused_elapsed_sec = 0.0
            self.breaks_count = 0
            self.last_resume_bookmark = None
            self.last_pause_reason = None
            self._schedule = []
            self._snooze_until_s = None
            self._snoozed_checkin_id = None
            self._answer_cam_start_s = None
            self.active_checkin = end_anchor_checkin
            self._recompute_camera_phase()

            state = self.get_public_state()
            self._emit("session_updated", state)
            if end_anchor_checkin:
                self._emit("checkin_prompt", end_anchor_checkin)
            return state

    def set_activity(self, activity: str, agent_stage: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            prev_act = self.activity
            prev_stage = self.agent_stage
            self.activity = activity
            if agent_stage is not None:
                self.agent_stage = agent_stage
            if self.active_session_id:
                self._advance_clock()
                self.db.update_session(
                    self.active_session_id,
                    current_activity=self.activity,
                    agent_stage=self.agent_stage,
                )
                pid = self._session_pid()
                self.db.add_context_event(
                    participant_id=pid,
                    session_id=self.active_session_id,
                    elapsed_work_sec=self.active_elapsed_sec,
                    event_type="activity_change",
                    payload={
                        "from_activity": prev_act,
                        "to_activity": self.activity,
                        "from_agent_stage": prev_stage,
                        "to_agent_stage": self.agent_stage,
                    },
                )
            state = self.get_public_state()
            self._emit("session_updated", state)
            return state

    # ---------------- Check-in Triggers & Responses ----------------

    def _should_include_q3(self, trigger_type: str, settings: Dict[str, Any]) -> bool:
        if trigger_type in ("start_anchor", "end_anchor", "reverse_feedback"):
            return False
        prob = float(settings.get("q3_probability", 0.5))
        return self.rng.random() < max(0.0, min(1.0, prob))

    def _fire_checkin(
        self,
        trigger_type: str,
        window_index: Optional[int] = None,
        force_q3: Optional[bool] = None,
        reverse_feedback: bool = False,
    ) -> Optional[Dict[str, Any]]:
        if not self.active_session_id:
            return None
        settings = self.db.get_settings()
        pid = self._session_pid()
        preset = self._get_preset()

        # On scheduled prompts, pause live preview so Slide 9 protocol (camera OFF at prompt T) is strictly honored
        if trigger_type.startswith("scheduled_") or trigger_type == "random":
            self.preview_camera_requested = False

        cam_enabled = bool(settings.get("eye_signals_enabled", True)) and self._has_eye_consent(pid)
        eye_summary = self.vision.summarize_pre_prompt(
            prompt_ts_s=self.clock(),
            primary_window_sec=float(preset.pre_prompt_primary_sec),
            camera_enabled=cam_enabled,
        )

        show_q3 = force_q3 if force_q3 is not None else self._should_include_q3(trigger_type, settings)
        show_sleepiness = bool(settings.get("sleepiness_item_enabled", False)) and not reverse_feedback

        rf_guess = None
        if reverse_feedback:
            mins = int(round(self.active_elapsed_sec / 60.0))
            perclos = eye_summary.get("pre_perclos_60s")
            if perclos is not None and perclos >= 10.0:
                rf_guess = f"You have worked {mins} min and recent eye closure (PERCLOS {perclos:.1f}%) increased — your attention may be dipping."
            else:
                rf_guess = f"You have been working for {mins} min on {self.activity.replace('_', ' ')} — how does this match your current focus?"

        chk = self.db.create_checkin(
            session_id=self.active_session_id,
            participant_id=pid,
            trigger_type=trigger_type,
            elapsed_work_sec=self.active_elapsed_sec,
            activity_at_prompt=self.activity,
            agent_stage=self.agent_stage,
            window_index=window_index,
            fatigue_frame="pre_prompt",
            show_q1=not reverse_feedback,
            show_q2=not reverse_feedback,
            show_q3=show_q3 if not reverse_feedback else False,
            show_sleepiness=show_sleepiness,
            reverse_feedback_guess=rf_guess,
            eye_summary=eye_summary,
            prompt_ms=int(self.clock() * 1000),
        )
        self.active_checkin = chk
        if trigger_type not in ("start_anchor", "end_anchor"):
            self._prompt_history_elapsed_sec.append(self.active_elapsed_sec)
        self._recompute_camera_phase()
        self._emit("checkin_prompt", chk)
        self._emit("session_updated", self.get_public_state())
        return chk

    def trigger_manual_checkin(
        self,
        trigger_type: str = "self_initiated",
        force_q3: Optional[bool] = None,
        reverse_feedback: bool = False,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            if not self.active_session_id:
                return None
            self._advance_clock()
            # If an old pending check-in exists, leave or return it unless it's already completed
            if self.active_checkin and self.active_checkin["status"] in ("pending", "answering"):
                return self.active_checkin
            return self._fire_checkin(
                trigger_type=trigger_type,
                force_q3=force_q3,
                reverse_feedback=reverse_feedback,
            )

    def handle_context_event(
        self,
        event_type: str,
        payload: Optional[Dict[str, Any]] = None,
        allow_event_prompt: bool = False,
    ) -> Dict[str, Any]:
        """Log work-context event (e.g. agent_waiting, natural_pause, input_cadence) and optionally trigger breakpoint check-in."""
        with self._lock:
            settings = self.db.get_settings()
            if not settings.get("work_context_enabled", True) and event_type not in ("camera_toggled", "calibration"):
                return {"logged": False, "reason": "work_context_disabled"}
            if self.active_session_id:
                self._advance_clock()
            pid = self._session_pid()
            evt = self.db.add_context_event(
                participant_id=pid,
                session_id=self.active_session_id,
                elapsed_work_sec=self.active_elapsed_sec,
                event_type=event_type,
                payload=payload or {},
            )

            triggered_checkin = None
            if (
                allow_event_prompt
                and self.active_session_id
                and self.status == "running"
                and self.active_checkin is None
                and event_type in ("agent_waiting", "natural_pause")
            ):
                preset = self._get_preset()
                # Enforce cooldown and hourly prompt cap (Questionnaire PDF p.3)
                since_last = self.active_elapsed_sec - self._last_event_prompt_elapsed_sec
                prompts_last_hr = sum(
                    1 for t in self._prompt_history_elapsed_sec if self.active_elapsed_sec - t <= 3600.0
                )
                if since_last >= preset.event_cooldown_sec and prompts_last_hr < preset.max_prompts_per_hour:
                    self._last_event_prompt_elapsed_sec = self.active_elapsed_sec
                    if event_type == "agent_waiting":
                        self.agent_stage = "agent_waiting"
                    triggered_checkin = self._fire_checkin(
                        trigger_type=event_type,
                        reverse_feedback=bool(settings.get("reverse_feedback_enabled", False)),
                    )

            return {"logged": True, "event": evt, "triggered_checkin": triggered_checkin}

    def start_answering_checkin(self, checkin_id: str) -> Optional[Dict[str, Any]]:
        """Mark exact moment participant starts answering -> starts optional exploratory answer camera window."""
        with self._lock:
            preset = self._get_preset()
            chk = self.db.mark_checkin_answer_started(
                checkin_id,
                primary_cutoff_sec=preset.primary_response_cutoff_sec,
                now_ms=int(self.clock() * 1000),
            )
            if not chk:
                return None
            if self.active_checkin and self.active_checkin["checkin_id"] == checkin_id:
                self.active_checkin = chk
                self._answer_cam_start_s = self.clock()
            self._recompute_camera_phase()
            self._emit("session_updated", self.get_public_state())
            return chk

    def submit_checkin(self, checkin_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            preset = self._get_preset()
            now_s = self.clock()
            answer_eye = {}
            if self._answer_cam_start_s is not None:
                answer_eye = self.vision.summarize_answer_window(self._answer_cam_start_s, now_s)
                self._answer_cam_start_s = None

            chk = self.db.submit_checkin(
                checkin_id,
                payload,
                primary_cutoff_sec=preset.primary_response_cutoff_sec,
                answer_eye_summary=answer_eye,
                now_ms=int(now_s * 1000),
            )
            if not chk:
                return None
            if self.active_checkin and self.active_checkin["checkin_id"] == checkin_id:
                self.active_checkin = None
                self._snooze_until_s = None
                self._snoozed_checkin_id = None
            self._recompute_camera_phase()
            self._emit("checkin_submitted", chk)
            self._emit("session_updated", self.get_public_state())
            return chk

    def snooze_checkin(self, checkin_id: str, snooze_sec: int = 300) -> Optional[Dict[str, Any]]:
        """Defer an active prompt by snooze_sec (default 5 min), persisted to DB and bounded by 15-min expiry."""
        with self._lock:
            if not self.active_checkin or self.active_checkin["checkin_id"] != checkin_id:
                return None
            self._snooze_until_s = self.clock() + snooze_sec
            self._snoozed_checkin_id = checkin_id
            snz_iso = datetime.fromtimestamp(self.clock(), tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            updated = self.db.mark_checkin_snoozed(checkin_id, now_iso=snz_iso)
            self.active_checkin = updated or {**self.active_checkin, "status": "snoozed"}
            pid = self._session_pid()
            self.db.add_context_event(
                participant_id=pid,
                session_id=self.active_session_id,
                elapsed_work_sec=self.active_elapsed_sec,
                event_type="checkin_snoozed",
                payload={"checkin_id": checkin_id, "snooze_sec": snooze_sec},
            )
            self._recompute_camera_phase()
            self._emit("session_updated", self.get_public_state())
            return self.active_checkin

    def resume_snoozed_checkin(self, checkin_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Allow participant to immediately reopen a snoozed check-in at a natural stopping point."""
        with self._lock:
            if not self.active_checkin or self.active_checkin["status"] != "snoozed":
                return None
            if checkin_id and self.active_checkin["checkin_id"] != checkin_id:
                return None
            cid = self.active_checkin["checkin_id"]
            self._snooze_until_s = None
            updated = self.db.mark_checkin_pending(cid)
            self.active_checkin = updated or {**self.active_checkin, "status": "pending"}
            self._recompute_camera_phase()
            self._emit("checkin_prompt", self.active_checkin)
            self._emit("session_updated", self.get_public_state())
            return self.active_checkin

    # ---------------- Periodic Tick & Camera Synchronization ----------------

    def _advance_clock(self) -> None:
        now = self.clock()
        if self._last_tick_s is None:
            self._last_tick_s = now
            return
        dt = max(0.0, now - self._last_tick_s)
        self._last_tick_s = now
        if self.active_session_id:
            if self.status == "running":
                self.active_elapsed_sec += dt
            elif self.status == "paused":
                self.paused_elapsed_sec += dt

    def tick(self) -> Dict[str, Any]:
        """Advance session timer, manage T-180s/T-120s/T camera windows, fire scheduled prompts, expire stale prompts."""
        with self._lock:
            now = self.clock()
            self._advance_clock()
            preset = self._get_preset()

            # 1. Check prompt expiry (15 min timeout -> status='expired', never imputed)
            if self.active_checkin and self.active_checkin["status"] in ("pending", "snoozed"):
                age_sec = (now * 1000.0 - self.active_checkin["prompt_ms"]) / 1000.0
                if age_sec >= preset.expire_after_sec:
                    expired = self.db.mark_checkin_expired(self.active_checkin["checkin_id"])
                    self.active_checkin = None
                    self._snooze_until_s = None
                    self._snoozed_checkin_id = None
                    if expired:
                        self._emit("checkin_expired", expired)

            # 2. Check snooze wake-up
            if self._snooze_until_s is not None and now >= self._snooze_until_s:
                if self.active_checkin and self.active_checkin["status"] == "snoozed":
                    cid = self.active_checkin["checkin_id"]
                    updated = self.db.mark_checkin_pending(cid)
                    self.active_checkin = updated or {**self.active_checkin, "status": "pending"}
                    self._snooze_until_s = None
                    self._emit("checkin_prompt", self.active_checkin)

            # 3. Check scheduled prompt windows when running and no active prompt blocking
            if self.active_session_id and self.status == "running" and self.active_checkin is None:
                self._extend_random_schedule_if_needed(preset)
                for item in self._schedule:
                    if not item["fired"] and self.active_elapsed_sec >= item["target_elapsed_sec"]:
                        item["fired"] = True
                        self._extend_random_schedule_if_needed(preset)
                        self.db.update_session(
                            self.active_session_id,
                            active_duration_sec=round(self.active_elapsed_sec, 2),
                            paused_duration_sec=round(self.paused_elapsed_sec, 2),
                            scheduled_windows=self._schedule,
                        )
                        self._fire_checkin(
                            trigger_type=item["trigger_type"],
                            window_index=item["index"],
                        )
                        break

            # Periodically flush active_duration_sec to SQLite (~every 5s, independent of tick rate)
            if self.active_session_id and (now - self._last_db_flush_s >= 5.0):
                self._last_db_flush_s = now
                self.db.update_session(
                    self.active_session_id,
                    active_duration_sec=round(self.active_elapsed_sec, 2),
                    paused_duration_sec=round(self.paused_elapsed_sec, 2),
                )

            self._recompute_camera_phase()

            # If synthetic simulator camera is selected and camera is active, step synthetic physiology
            settings = self.db.get_settings()
            if (
                settings.get("eye_signals_enabled", True)
                and settings.get("camera_source") == "simulator"
                and self.is_camera_active()
            ):
                tel = self.vision.step_synthetic(
                    elapsed_work_sec=self.active_elapsed_sec,
                    phase=self.camera_phase,
                    timestamp_s=now,
                )
                self.maybe_persist_eye_sample(tel)

            return self.get_public_state()

    def _recompute_camera_phase(self) -> str:
        settings = self.db.get_settings()
        if not settings.get("eye_signals_enabled", True):
            self.camera_phase = "off"
            return self.camera_phase

        # Enforce explicit informed consent before camera activation (Questionnaire PDF p.3)
        if not self._has_eye_consent():
            self.camera_phase = "consent_required"
            return self.camera_phase

        # Check active check-in phase first (Slide 9: camera OFF when prompt fires; ON during answer if exploratory)
        if self.active_checkin:
            if self.active_checkin["status"] == "answering":
                if settings.get("answer_camera_exploratory", True):
                    self.camera_phase = "answer_exploratory"
                else:
                    self.camera_phase = "await_response"
                return self.camera_phase
            if self.active_checkin["status"] == "pending":
                self.camera_phase = "live_preview" if self.preview_camera_requested else "await_response"
                return self.camera_phase

        if self.active_session_id and self.status == "running":
            preset = self._get_preset()
            next_unfired = next((i for i in self._schedule if not i["fired"]), None)
            if next_unfired is not None:
                rem = next_unfired["target_elapsed_sec"] - self.active_elapsed_sec
                if 0.0 < rem <= preset.pre_prompt_primary_sec:
                    self.camera_phase = "primary_120s"
                    return self.camera_phase
                if preset.pre_prompt_primary_sec < rem <= preset.pre_prompt_total_sec:
                    self.camera_phase = "reserve_60s"
                    return self.camera_phase

        self.camera_phase = "live_preview" if self.preview_camera_requested else "standby"
        return self.camera_phase

    def is_camera_active(self) -> bool:
        return self.camera_phase in ("reserve_60s", "primary_120s", "answer_exploratory", "live_preview")

    def set_preview_camera(self, enabled: bool) -> Dict[str, Any]:
        with self._lock:
            self.preview_camera_requested = bool(enabled)
            self._recompute_camera_phase()
            return self.get_public_state()

    def maybe_persist_eye_sample(self, telemetry: Dict[str, Any]) -> None:
        """Persist derived numeric eye telemetry to SQLite at ~1 Hz during active sensing windows (zero raw frames)."""
        now_s = telemetry.get("timestamp_ms", epoch_ms()) / 1000.0
        if now_s - self._last_persisted_eye_s < 1.0:
            return
        if not self.active_session_id and self.camera_phase != "live_preview":
            return
        self._last_persisted_eye_s = now_s
        pid = self._session_pid()
        cid = self.active_checkin["checkin_id"] if self.active_checkin else None
        self.db.add_eye_sample(
            participant_id=pid,
            session_id=self.active_session_id,
            checkin_id=cid,
            phase=self.camera_phase,
            ear_left=telemetry.get("ear_left"),
            ear_right=telemetry.get("ear_right"),
            ear_avg=telemetry.get("ear_avg"),
            is_valid=bool(telemetry.get("is_valid")),
            is_closed=bool(telemetry.get("is_closed")),
            facing_screen=bool(telemetry.get("facing_screen")),
            perclos_60s=telemetry.get("perclos_60s"),
            valid_sec_60s=float(telemetry.get("valid_sec_60s") or 0.0),
            blink_detected=bool(telemetry.get("blink_detected")),
            source=str(telemetry.get("algorithm") or "opencv"),
            timestamp_ms=int(telemetry.get("timestamp_ms") or epoch_ms()),
        )

    def get_public_state(self) -> Dict[str, Any]:
        """Return participant-safe UI state.

        IMPORTANT: Deliberately omits upcoming prompt timestamps / countdowns (ref [9]).
        """
        with self._lock:
            settings = self.db.get_settings()
            visible_checkin = None
            if self.active_checkin and self.active_checkin["status"] != "snoozed":
                visible_checkin = self.active_checkin
            return {
                "active_session_id": self.active_session_id,
                "active_participant_id": self.active_participant_id,
                "viewing_participant_id": settings.get("participant_id", "P01"),
                "status": self.status,
                "activity": self.activity,
                "agent_stage": self.agent_stage,
                "sampling_strategy": self.sampling_strategy,
                "elapsed_work_sec": round(self.active_elapsed_sec, 1),
                "paused_sec": round(self.paused_elapsed_sec, 1),
                "breaks_count": self.breaks_count,
                "last_resume_bookmark": self.last_resume_bookmark,
                "last_pause_reason": self.last_pause_reason,
                "eye_consent_granted": self._has_eye_consent(),
                "camera_enabled": bool(settings.get("eye_signals_enabled", True)),
                "camera_active": self.is_camera_active(),
                "camera_phase": self.camera_phase,
                "camera_source": settings.get("camera_source", "browser"),
                "preview_camera_requested": self.preview_camera_requested,
                "active_checkin": visible_checkin,
                "has_snoozed_checkin": bool(self.active_checkin and self.active_checkin["status"] == "snoozed"),
                "snoozed_checkin_id": self.active_checkin["checkin_id"] if (self.active_checkin and self.active_checkin["status"] == "snoozed") else None,
                "telemetry": self.vision.get_latest_telemetry(),
            }

    def get_researcher_schedule_debug(self) -> Dict[str, Any]:
        """Researcher-only schedule view (never shown on the participant Focus Widget)."""
        with self._lock:
            return {
                "active_session_id": self.active_session_id,
                "elapsed_work_sec": round(self.active_elapsed_sec, 1),
                "camera_phase": self.camera_phase,
                "schedule": list(self._schedule),
            }
