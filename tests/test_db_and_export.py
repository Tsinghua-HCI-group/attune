"""Tests for SQLite persistence, psychometric coding, PVT-B metrics, and CSV/JSON exports."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from attune.db import AttuneDB
from attune.demo_seed import seed_pilot_demo_data


def test_checkin_coding_and_csv_positive_focus(tmp_path: Path) -> None:
    db = AttuneDB(tmp_path / "test.db")
    try:
        ses = db.create_session("P01", "coding", "pilot_3_window", [])
        chk = db.create_checkin(
            session_id=ses["session_id"],
            participant_id="P01",
            trigger_type="scheduled_w1",
            elapsed_work_sec=720.0,
            activity_at_prompt="coding",
            show_q1=True,
            show_q2=True,
            show_q3=False,
        )
        assert chk["difficulty_status"] == "not_shown"
        assert chk["attention_raw"] is None
        assert chk["mental_fatigue_vas"] is None

        # Submit Q1=4 (off-task lean), Q2=68.5; Q3 remains not_shown
        sub = db.submit_checkin(
            chk["checkin_id"],
            {"status": "completed", "attention_raw": 4, "mental_fatigue_vas": 68.5},
        )
        assert sub["attention_raw"] == 4
        assert sub["attention_status"] == "answered"
        assert sub["mental_fatigue_vas"] == 68.5
        assert sub["difficulty_status"] == "not_shown"

        # CSV must preserve raw Q1=4 AND derive attention_positive_focus = 7 - 4 = 3
        csv_text = db.export_table_csv("checkins")
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        assert len(rows) == 1
        assert rows[0]["attention_raw"] == "4"
        assert rows[0]["attention_positive_focus"] == "3"
        assert rows[0]["difficulty_status"] == "not_shown"

        # Validation guards
        with pytest.raises(ValueError):
            db.submit_checkin(chk["checkin_id"], {"attention_raw": 7})
        with pytest.raises(ValueError):
            db.submit_checkin(chk["checkin_id"], {"mental_fatigue_vas": 101})
    finally:
        db.close()


def test_missingness_distinct_coding(tmp_path: Path) -> None:
    db = AttuneDB(tmp_path / "missing.db")
    try:
        ses = db.create_session("P01", "ai_collab", "pilot_3_window", [])
        chk = db.create_checkin(
            session_id=ses["session_id"],
            participant_id="P01",
            trigger_type="agent_waiting",
            elapsed_work_sec=900.0,
            activity_at_prompt="ai_collab",
            show_q1=True,
            show_q2=True,
            show_q3=True,
        )
        sub = db.submit_checkin(
            chk["checkin_id"],
            {
                "status": "completed",
                "attention_raw": None,
                "attention_status": "not_applicable",
                "mental_fatigue_vas": None,
                "fatigue_status": "unsure",
                "task_difficulty": None,
                "difficulty_status": "skipped",
            },
        )
        assert sub["attention_status"] == "not_applicable"
        assert sub["fatigue_status"] == "unsure"
        assert sub["difficulty_status"] == "skipped"
        assert sub["attention_raw"] is None
        assert sub["mental_fatigue_vas"] is None
    finally:
        db.close()


def test_pvt_metrics_and_demo_isolation(tmp_path: Path) -> None:
    db = AttuneDB(tmp_path / "pvt.db")
    try:
        trials = [
            {"trial": 1, "isi_ms": 1500, "rt_ms": 220.0, "status": "valid"},
            {"trial": 2, "isi_ms": 2100, "rt_ms": 260.0, "status": "valid"},
            {"trial": 3, "isi_ms": 3100, "rt_ms": 410.0, "status": "valid"},  # lapse >= 355ms
            {"trial": 4, "isi_ms": 1200, "rt_ms": 75.0, "status": "false_start"},  # false start < 100ms
            {"trial": 5, "isi_ms": 1800, "rt_ms": 0.0, "status": "false_start"},
        ]
        run = db.create_pvt_run(
            participant_id="P01",
            session_id=None,
            mode="standard_3m",
            started_at="2026-12-01T10:00:00Z",
            ended_at="2026-12-01T10:03:00Z",
            duration_sec=180.0,
            trials=trials,
            is_demo=False,
        )
        assert run["valid_trials"] == 3
        assert run["lapses_355ms"] == 1
        assert run["false_starts"] == 2
        assert run["median_rt_ms"] == 260.0
        assert run["mean_inv_rt"] is not None and run["mean_inv_rt"] > 3.0

        # Seed demo data, then clear demo data -> real PVT run MUST survive
        seed_pilot_demo_data(db)
        assert len(db.list_sessions(include_demo=True)) == 36
        db.clear_demo_data()
        assert len(db.list_sessions(include_demo=True)) == 0
        assert len(db.list_pvt_runs(include_demo=True)) == 1
    finally:
        db.close()
