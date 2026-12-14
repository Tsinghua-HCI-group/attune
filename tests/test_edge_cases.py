"""Deep edge-case & regression tests: legacy schema migration, restart recovery, and boundary invariants."""

from __future__ import annotations

import random
import sqlite3
from pathlib import Path

from attune import __version__
from attune.analytics import compute_exploratory_loso_evaluation, compute_variance_decomposition
from attune.codebook import build_research_zip_bytes, generate_data_dictionary_md
from attune.db import AttuneDB
from attune.scheduler import SessionManager
from attune.vision import EyeSignalEngine


class StepClock:
    def __init__(self, start: float = 1_750_000_000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, sec: float) -> None:
        self.t += sec


def test_legacy_v01_database_migrates_without_data_loss(tmp_path: Path) -> None:
    """Create a minimal v0.1 schema missing all v0.2-v0.5 columns, insert a row, then open with AttuneDB."""
    db_file = tmp_path / "legacy_v01.db"
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE settings (key TEXT PRIMARY KEY, value_json TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE participants (
            participant_id TEXT PRIMARY KEY,
            chronotype TEXT NOT NULL DEFAULT 'intermediate',
            ear_baseline REAL,
            ear_closure_threshold REAL,
            calibration_meta_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE sessions (
            session_id TEXT PRIMARY KEY,
            participant_id TEXT NOT NULL,
            activity_initial TEXT NOT NULL,
            current_activity TEXT NOT NULL,
            agent_stage TEXT NOT NULL DEFAULT 'none',
            sampling_strategy TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'ended',
            started_at TEXT NOT NULL,
            started_ms INTEGER NOT NULL,
            ended_at TEXT,
            ended_ms INTEGER,
            active_duration_sec REAL NOT NULL DEFAULT 0,
            paused_duration_sec REAL NOT NULL DEFAULT 0,
            scheduled_windows_json TEXT,
            start_fatigue_anchor REAL,
            end_fatigue_anchor REAL,
            is_demo INTEGER NOT NULL DEFAULT 0,
            notes TEXT
        );
        CREATE TABLE checkins (
            checkin_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            participant_id TEXT NOT NULL,
            trigger_type TEXT NOT NULL,
            window_index INTEGER,
            question_version TEXT NOT NULL,
            prompt_at TEXT NOT NULL,
            prompt_ms INTEGER NOT NULL,
            answer_started_at TEXT,
            answer_started_ms INTEGER,
            answered_at TEXT,
            answered_ms INTEGER,
            elapsed_work_sec REAL NOT NULL DEFAULT 0,
            response_latency_sec REAL,
            completion_duration_sec REAL,
            within_5min_primary INTEGER,
            status TEXT NOT NULL DEFAULT 'completed',
            activity_at_prompt TEXT,
            agent_stage TEXT DEFAULT 'none',
            attention_raw INTEGER,
            attention_status TEXT NOT NULL DEFAULT 'answered',
            mental_fatigue_vas REAL,
            fatigue_status TEXT NOT NULL DEFAULT 'answered',
            fatigue_frame TEXT NOT NULL DEFAULT 'pre_prompt',
            task_difficulty INTEGER,
            difficulty_status TEXT NOT NULL DEFAULT 'not_shown',
            sleepiness_score INTEGER,
            sleepiness_status TEXT NOT NULL DEFAULT 'not_shown',
            reverse_feedback_guess TEXT,
            reverse_feedback_response TEXT,
            pre_window_sec REAL,
            pre_valid_ratio REAL,
            pre_valid_sec REAL,
            pre_ear_30s_mean REAL,
            pre_ear_120s_mean REAL,
            pre_ear_std REAL,
            pre_perclos_60s REAL,
            pre_perclos_120s REAL,
            pre_blink_rate REAL,
            eye_quality_flag TEXT,
            eye_algorithm TEXT,
            eye_ear_baseline REAL,
            eye_closure_threshold REAL,
            answer_valid_ratio REAL,
            answer_ear_mean REAL,
            answer_perclos REAL,
            is_demo INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO participants VALUES ('P99', 'evening', 0.31, 0.22, NULL, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z');
        INSERT INTO sessions VALUES ('ses_old', 'P99', 'coding', 'coding', 'none', 'pilot_3_window', 'ended', '2026-12-01T01:00:00Z', 1796086800000, '2026-12-01T02:00:00Z', 1796090400000, 3600, 0, '[]', 20, 55, 0, 'old note');
        """
    )
    conn.commit()
    conn.close()

    # Opening with current AttuneDB must migrate all new columns and preserve P99 + ses_old
    db = AttuneDB(db_file)
    try:
        p = db.get_participant("P99")
        assert p is not None
        assert p["chronotype"] == "evening"
        assert p["eye_consent_granted"] == 0

        ses = db.get_session("ses_old")
        assert ses is not None
        assert ses["breaks_count"] == 0
        assert ses["notes"] == "old note"

        # New columns work seamlessly on migrated DB
        chk = db.create_checkin("ses_old", "P99", "self_initiated", 120.0, "coding", eye_summary={"pre_prolonged_closures": 2})
        assert chk["pre_prolonged_closures"] == 2
        assert chk["snooze_count"] == 0
    finally:
        db.close()


def test_server_restart_recovers_session_bookmark_and_snooze_timer(tmp_path: Path) -> None:
    db_file = tmp_path / "recover.db"
    clock = StepClock(1_760_000_000.0)
    db1 = AttuneDB(db_file)
    db1.update_settings({"start_end_anchors_enabled": False, "sampling_strategy": "pilot_3_window"})
    mgr1 = SessionManager(db=db1, vision=EyeSignalEngine(), rng=random.Random(5), clock=clock)

    try:
        mgr1.start_session(activity="data_analysis")
        clock.advance(42)
        mgr1.tick()
        mgr1.pause_session(reason="break", resume_bookmark="Check residual plot normality")
        chk = mgr1.trigger_manual_checkin("self_initiated")
        assert chk is not None
        mgr1.snooze_checkin(chk["checkin_id"], snooze_sec=300)
        saved_sid = mgr1.active_session_id
    finally:
        db1.close()

    # Simulate fresh process rebooting 10 seconds later on the same SQLite DB
    clock.advance(10)
    db2 = AttuneDB(db_file)
    mgr2 = SessionManager(db=db2, vision=EyeSignalEngine(), rng=random.Random(5), clock=clock)
    try:
        st = mgr2.get_public_state()
        assert st["active_session_id"] == saved_sid
        assert st["status"] == "paused"
        assert st["breaks_count"] == 1
        assert st["last_resume_bookmark"] == "Check residual plot normality"
        assert st["has_snoozed_checkin"] is True
        assert mgr2._snooze_until_s is not None

        # Advancing past restored snooze timer wakes prompt back to pending!
        clock.advance(400)
        st_woke = mgr2.tick()
        assert st_woke["has_snoozed_checkin"] is False
        assert st_woke["active_checkin"] is not None
        assert st_woke["active_checkin"]["status"] == "pending"
    finally:
        db2.close()


def test_sparse_analytics_and_codebook_integrity(tmp_path: Path) -> None:
    # Single-value / zero-variance edge cases must not divide by zero or crash
    obs = [
        {"session_id": "s1", "participant_id": "P01", "mental_fatigue_vas": 50.0},
        {"session_id": "s1", "participant_id": "P01", "mental_fatigue_vas": 50.0},
        {"session_id": "s2", "participant_id": "P01", "mental_fatigue_vas": 50.0},
        {"session_id": "s2", "participant_id": "P01", "mental_fatigue_vas": 50.0},
    ]
    vd = compute_variance_decomposition(obs)
    assert vd["status"] == "exploratory"
    assert vd["within_session_sd"] == 0.0

    loso = compute_exploratory_loso_evaluation(obs)
    assert loso["status"] == "insufficient_data"

    dd = generate_data_dictionary_md()
    assert "attention_positive_focus" in dd
    assert "eye_perclos_definition" in dd
    assert "pre_prolonged_closures" in dd

    db = AttuneDB(tmp_path / "zip_empty.db")
    try:
        zbytes = build_research_zip_bytes(db, include_demo=False)
        assert len(zbytes) > 200
        assert __version__.startswith("0.")
    finally:
        db.close()


def test_multi_participant_switch_never_contaminates_active_session(tmp_path: Path) -> None:
    """Switching viewed participant_id mid-session must keep all session events/check-ins bound to owning participant."""
    clock = StepClock(1_770_000_000.0)
    db = AttuneDB(tmp_path / "iso.db")
    db.update_settings({"participant_id": "P01", "start_end_anchors_enabled": False, "sampling_strategy": "pilot_3_window"})
    mgr = SessionManager(db=db, vision=EyeSignalEngine(), rng=random.Random(11), clock=clock)

    try:
        mgr.set_eye_consent(granted=True, participant_id="P01")
        mgr.start_session(activity="ai_collab", agent_stage="prompting")
        assert mgr.get_public_state()["active_participant_id"] == "P01"

        # Researcher switches topbar dropdown to inspect P02 while P01's session is still running
        db.ensure_participant("P02", chronotype="morning")
        updated_settings = db.update_settings({"participant_id": "P02"})
        # Switching participant_id must preserve P02's recorded chronotype & reflect it in settings!
        assert db.get_participant("P02")["chronotype"] == "morning"
        assert updated_settings["chronotype"] == "morning"
        st = mgr.get_public_state()
        assert st["active_participant_id"] == "P01"
        assert st["viewing_participant_id"] == "P02"

        # Pause, resume, check-in, and end session -> ALL must belong to P01, ZERO to P02
        mgr.pause_session(reason="break", resume_bookmark="Check model logs")
        mgr.resume_session()
        chk = mgr.trigger_manual_checkin("self_initiated")
        assert chk is not None and chk["participant_id"] == "P01"
        mgr.start_answering_checkin(chk["checkin_id"])

        # Ending session while check-in is 'answering' must cleanly resolve it to 'skipped' (no orphan 'answering' row)
        mgr.end_session(create_end_anchor=False)
        final_chk = db.get_checkin(chk["checkin_id"])
        assert final_chk is not None and final_chk["status"] == "skipped"
        assert len(db.list_checkins(participant_id="P02")) == 0
        assert len(db.list_context_events(participant_id="P02")) == 0
        assert len(db.list_context_events(participant_id="P01")) >= 4
    finally:
        db.close()


def test_scheduled_prompt_overrides_live_preview_per_slide9(tmp_path: Path) -> None:
    clock = StepClock(1_780_000_000.0)
    db = AttuneDB(tmp_path / "slide9.db")
    db.update_settings({"start_end_anchors_enabled": False, "sampling_strategy": "demo_fast"})
    mgr = SessionManager(db=db, vision=EyeSignalEngine(), rng=random.Random(12), clock=clock)

    try:
        mgr.set_eye_consent(granted=True)
        mgr.start_session(activity="coding", sampling_strategy="demo_fast")
        mgr.set_preview_camera(True)
        assert mgr.get_public_state()["camera_active"] is True

        target = mgr.get_researcher_schedule_debug()["schedule"][0]["target_elapsed_sec"]
        clock.advance(target + 1)
        st = mgr.tick()
        assert st["active_checkin"] is not None
        # Slide 9 protocol: camera turns OFF immediately when scheduled prompt T fires
        assert st["camera_phase"] == "await_response"
        assert st["camera_active"] is False
    finally:
        db.close()
