"""Tests for Personal Fatigue Profile, Timetable coverage guards, associations, and pilot demo seed."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from attune.analytics import (
    compute_mini_insights,
    compute_personal_fatigue_profile,
    compute_pilot_readiness,
    compute_study_overview,
)
from attune.db import AttuneDB
from attune.demo_seed import seed_pilot_demo_data


def test_timetable_insufficient_data_guard(tmp_path: Path) -> None:
    db = AttuneDB(tmp_path / "empty.db")
    try:
        prof = compute_personal_fatigue_profile(db, "P01")
        assert all(b["coverage"] == "insufficient" for b in prof["timetable"])
        assert all(b["suggestion_key"] == "insufficient_data" for b in prof["timetable"])

        readiness = compute_pilot_readiness(db)
        assert readiness["overall_status"] == "not_started"
        assert readiness["passed_gates"] == 0
    finally:
        db.close()


def test_seeded_pilot_analytics_and_cli_export(tmp_path: Path) -> None:
    db_path = tmp_path / "pilot.db"
    db = AttuneDB(db_path)
    try:
        summary = seed_pilot_demo_data(db)
        assert summary["participants"] == 6
        assert summary["sessions"] == 36
        assert summary["pvt_runs"] == 36

        mini = compute_mini_insights(db, "P01")
        assert mini["completed_checkins"] >= 10
        assert mini["total_focus_sec"] > 6 * 6000

        prof = compute_personal_fatigue_profile(db, "P01")
        assert prof["feasibility"]["sessions_recorded"] == 6
        assert prof["feasibility"]["scheduled_prompts"] == 18
        assert prof["feasibility"]["usable_multimodal_obs"] >= 8

        # P01 has a rising fatigue slope -> 0-25 min should be lower than 95-120 min
        band_map = {b["band"]: b for b in prof["timetable"]}
        assert band_map["0–25 min"]["fatigue_mean"] < band_map["95–120 min"]["fatigue_mean"]
        assert band_map["0–25 min"]["coverage"] in ("preliminary", "emerging")

        # LOSO exploratory model comparison should run across 6 sessions
        loso = prof["loso_evaluation"]
        assert loso["status"] == "exploratory_loso_cv"
        assert loso["n_sessions_cv"] >= 5
        assert loso["baseline_mae"] is not None and loso["multimodal_mae"] is not None
        assert len(prof["recent_sessions"]) == 6

        overview = compute_study_overview(db)
        assert overview["participant_count"] == 6
        assert overview["total_sessions"] == 36
        vd = overview["cohort_variance_decomposition"]
        assert vd["status"] == "exploratory"
        assert vd["between_person_sd"] is not None and vd["within_session_sd"] is not None
        share_sum = sum(vd["var_share_pct"].values())
        assert 99.0 <= share_sum <= 101.0
        chrono_map = {c["participant_id"]: c["chronotype"] for c in overview["cohort"]}
        assert chrono_map["P01"] == "morning"
        assert chrono_map["P02"] == "morning"
        assert chrono_map["P04"] == "evening"
        assert chrono_map["P06"] == "evening"

        readiness = compute_pilot_readiness(db)
        assert readiness["overall_status"] == "ready"
        assert readiness["passed_gates"] == readiness["total_gates"] == 6
    finally:
        db.close()

    # Verify CLI research export script generates CSVs + JSON + matplotlib cohort PNG
    out_dir = tmp_path / "exports"
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "export_study_report.py"
    proc = subprocess.run(
        [sys.executable, str(script_path), "--db", str(db_path), "--out", str(out_dir)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Exported study CSVs" in proc.stdout
    for fname in (
        "attune_checkins.csv",
        "attune_sessions.csv",
        "attune_eye_samples.csv",
        "attune_pvt_runs.csv",
        "attune_study_overview.json",
        "DATA_DICTIONARY.md",
        "cohort_fatigue_profile.png",
        "multimodal_perclos_vs_fatigue.png",
    ):
        p = out_dir / fname
        assert p.exists() and p.stat().st_size > 0

    # Verify offline QA validator CLI passes on seeded pilot DB
    verify_script = Path(__file__).resolve().parent.parent / "scripts" / "verify_pilot_data.py"
    vproc = subprocess.run(
        [sys.executable, str(verify_script), "--db", str(db_path), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    import json

    vreport = json.loads(vproc.stdout)
    assert vreport["ok"] is True
    assert vreport["diagnostics"]["sqlite_integrity"] == "ok"
    assert vreport["pilot_readiness"]["overall_status"] == "ready"
