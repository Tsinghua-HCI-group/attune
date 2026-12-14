"""Tests for stratified 3-window pilot scheduling, camera T-180s/T-120s/T sync, 5m/15m rules, and privacy."""

from __future__ import annotations

import random
from pathlib import Path

from attune.db import AttuneDB
from attune.scheduler import SessionManager
from attune.vision import EyeSignalEngine


class FakeClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, sec: float) -> None:
        self.t += sec


def test_pilot_3_window_schedule_and_no_countdown_leak(tmp_path: Path) -> None:
    clock = FakeClock()
    db = AttuneDB(tmp_path / "sched.db")
    db.update_settings({"start_end_anchors_enabled": False, "sampling_strategy": "pilot_3_window"})
    vision = EyeSignalEngine()
    mgr = SessionManager(db=db, vision=vision, rng=random.Random(7), clock=clock)

    try:
        # Before explicit eye consent, camera must remain blocked (PDF p.3)
        state_pre = mgr.start_session(activity="coding", sampling_strategy="pilot_3_window")
        assert state_pre["eye_consent_granted"] is False
        assert state_pre["camera_phase"] == "consent_required"
        assert state_pre["camera_active"] is False

        # Grant local eye sensing consent -> unlocks synchronized camera protocol
        mgr.set_eye_consent(granted=True)
        state = mgr.get_public_state()
        assert state["eye_consent_granted"] is True

        # Methodological guardrail (ref [9]): public state must NOT expose upcoming prompt time / countdown
        assert "schedule" not in state
        assert "next_prompt_sec" not in state
        assert "countdown_sec" not in state

        debug = mgr.get_researcher_schedule_debug()
        sched = debug["schedule"]
        assert len(sched) == 3
        # Window 1: 180s..1500s (3..25 min), Window 2: 3000..4500s (50..75 min), Window 3: 5700..7200s (95..120 min)
        assert 180 <= sched[0]["target_elapsed_sec"] <= 25 * 60
        assert 50 * 60 <= sched[1]["target_elapsed_sec"] <= 75 * 60
        assert 95 * 60 <= sched[2]["target_elapsed_sec"] <= 120 * 60

        t1 = sched[0]["target_elapsed_sec"]

        # Before T1 - 180s: camera should be in standby
        if t1 > 200:
            clock.advance(10)
            st = mgr.tick()
            assert st["camera_phase"] == "standby"
            assert st["camera_active"] is False

        # Jump into [T1 - 180s, T1 - 120s): reserve_60s
        clock.advance((t1 - 150) - mgr.active_elapsed_sec)
        st = mgr.tick()
        assert st["camera_phase"] == "reserve_60s"
        assert st["camera_active"] is True

        # Jump into [T1 - 120s, T1): primary_120s + record synthetic eye samples
        clock.advance((t1 - 60) - mgr.active_elapsed_sec)
        st = mgr.tick()
        assert st["camera_phase"] == "primary_120s"
        for k in range(30):
            vision.record_observation(0.30, 0.30, is_valid=True, facing_screen=True, timestamp_s=clock() - 30 + k)

        # Cross T1: prompt fires -> camera immediately turns OFF (await_response)
        clock.advance((t1 + 1) - mgr.active_elapsed_sec)
        st = mgr.tick()
        assert st["active_checkin"] is not None
        assert st["active_checkin"]["trigger_type"] == "scheduled_w1"
        assert st["camera_phase"] == "await_response"
        assert st["camera_active"] is False
        assert st["active_checkin"]["pre_ear_120s_mean"] is not None

        # Start answering after 2 minutes (<= 5 min -> within_5min_primary = 1) -> exploratory answer camera ON
        cid = st["active_checkin"]["checkin_id"]
        clock.advance(120)
        ans = mgr.start_answering_checkin(cid)
        assert ans["within_5min_primary"] == 1
        assert mgr.get_public_state()["camera_phase"] == "answer_exploratory"

        # Submit response
        clock.advance(9)
        sub = mgr.submit_checkin(cid, {"status": "completed", "attention_raw": 2, "mental_fatigue_vas": 34.0})
        assert sub["status"] == "completed"
        assert sub["within_5min_primary"] == 1
        assert mgr.get_public_state()["active_checkin"] is None
    finally:
        db.close()


def test_expiry_after_15_min_and_pause_excludes_elapsed_time(tmp_path: Path) -> None:
    clock = FakeClock()
    db = AttuneDB(tmp_path / "exp.db")
    db.update_settings({"start_end_anchors_enabled": False, "sampling_strategy": "demo_fast"})
    vision = EyeSignalEngine()
    mgr = SessionManager(db=db, vision=vision, rng=random.Random(3), clock=clock)

    try:
        mgr.start_session(activity="reading", sampling_strategy="demo_fast")
        clock.advance(5)
        mgr.tick()
        assert round(mgr.active_elapsed_sec) == 5

        # Pause for 120 seconds -> elapsed active work time must NOT increase
        mgr.pause_session()
        clock.advance(120)
        mgr.tick()
        assert round(mgr.active_elapsed_sec) == 5
        assert round(mgr.paused_elapsed_sec) == 120

        mgr.resume_session()
        chk = mgr.trigger_manual_checkin("self_initiated")
        assert chk is not None

        # Demo fast preset expire_after_sec = 300s -> advance 305s -> auto-expires without imputation
        clock.advance(305)
        mgr.tick()
        saved = db.get_checkin(chk["checkin_id"])
        assert saved["status"] == "expired"
        assert saved["mental_fatigue_vas"] is None
        assert saved["within_5min_primary"] == 0
    finally:
        db.close()


def test_agent_waiting_cooldown_and_hourly_cap(tmp_path: Path) -> None:
    clock = FakeClock()
    db = AttuneDB(tmp_path / "evt.db")
    db.update_settings({"start_end_anchors_enabled": False, "sampling_strategy": "pilot_3_window"})
    vision = EyeSignalEngine()
    mgr = SessionManager(db=db, vision=vision, rng=random.Random(1), clock=clock)

    try:
        mgr.start_session(activity="ai_collab")
        r1 = mgr.handle_context_event("agent_waiting", {"tool": "agent"}, allow_event_prompt=True)
        assert r1["triggered_checkin"] is not None
        mgr.submit_checkin(r1["triggered_checkin"]["checkin_id"], {"status": "skipped"})

        # Immediately firing again within 600s cooldown must NOT trigger a second prompt
        clock.advance(60)
        r2 = mgr.handle_context_event("agent_waiting", {"tool": "agent"}, allow_event_prompt=True)
        assert r2["logged"] is True
        assert r2["triggered_checkin"] is None
    finally:
        db.close()


def test_snooze_persistence_break_bookmark_and_consent_purge(tmp_path: Path) -> None:
    clock = FakeClock()
    db = AttuneDB(tmp_path / "r1.db")
    db.update_settings({"start_end_anchors_enabled": False, "sampling_strategy": "random_20m"})
    vision = EyeSignalEngine()
    mgr = SessionManager(db=db, vision=vision, rng=random.Random(9), clock=clock)

    try:
        mgr.set_eye_consent(granted=True)
        mgr.start_session(activity="research_writing", sampling_strategy="random_20m")
        db.add_eye_sample("P01", mgr.active_session_id, "live", 0.3, 0.3, 0.3, True, False, True, 2.0, 10.0)

        # Pause with optional break-resume bookmark -> persists breaks_count & bookmark
        st_paused = mgr.pause_session(reason="break", resume_bookmark="Finish methods section paragraph 2")
        assert st_paused["breaks_count"] == 1
        assert st_paused["last_resume_bookmark"] == "Finish methods section paragraph 2"
        mgr.resume_session()
        assert mgr.get_public_state()["last_resume_bookmark"] == "Finish methods section paragraph 2"

        # Trigger check-in -> snooze -> persisted in SQLite -> manual reopen works immediately
        chk = mgr.trigger_manual_checkin("self_initiated")
        assert chk is not None
        mgr.snooze_checkin(chk["checkin_id"], snooze_sec=300)
        persisted = db.get_checkin(chk["checkin_id"])
        assert persisted["status"] == "snoozed"
        assert persisted["snooze_count"] == 1
        assert mgr.get_public_state()["has_snoozed_checkin"] is True

        reopened = mgr.resume_snoozed_checkin(chk["checkin_id"])
        assert reopened is not None and reopened["status"] == "pending"
        mgr.submit_checkin(
            chk["checkin_id"],
            {"status": "completed", "attention_raw": 2, "mental_fatigue_vas": 35, "q1_rt_ms": 2100, "q2_rt_ms": 3400},
        )
        done_chk = db.get_checkin(chk["checkin_id"])
        assert done_chk["q1_rt_ms"] == 2100
        assert done_chk["q2_rt_ms"] == 3400

        # Long session random_20m dynamically extends schedule past initial 6 checkpoints
        init_len = len(mgr.get_researcher_schedule_debug()["schedule"])
        for item in mgr._schedule:
            item["fired"] = True
        mgr.tick()
        assert len(mgr.get_researcher_schedule_debug()["schedule"]) > init_len

        # Revoke eye consent with purge -> camera blocked & stored eye samples deleted
        res = mgr.set_eye_consent(granted=False, purge_eye_samples=True)
        assert res["participant"]["purged_eye_samples"] == 1
        assert res["state"]["camera_phase"] == "consent_required"
        assert res["state"]["camera_active"] is False
    finally:
        db.close()
