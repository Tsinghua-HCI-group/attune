"""Auto-generated research codebook & ZIP bundle builder for Attune study exports."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any, Dict

from .analytics import compute_study_overview
from .config import QUESTION_VERSION
from .db import AttuneDB, utc_now_iso


def generate_data_dictionary_md() -> str:
    return f"""# Attune Study Export — Data Dictionary & Measurement Codebook

- **Question Version**: `{QUESTION_VERSION}`
- **Generated At (UTC)**: `{utc_now_iso()}`
- **Privacy Note**: No raw webcam frames, audio, screen captures, or keystroke contents are collected or stored. All eye metrics are derived locally in memory.

---

## 1. `attune_checkins.csv` (Primary Aligned EMA + Eye Feature Table)

Each row represents one micro check-in prompt (scheduled, random, breakpoint/agent-waiting, self-initiated, start/end anchor, or experimental reverse feedback).

| Column | Scale / Values | Scientific Notes |
| --- | --- | --- |
| `checkin_id`, `session_id`, `participant_id` | String IDs | Anonymous participant & session linkage keys. |
| `trigger_type` | `scheduled_w1`, `scheduled_w2`, `scheduled_w3`, `random`, `self_initiated`, `agent_waiting`, `natural_pause`, `start_anchor`, `end_anchor`, `reverse_feedback` | Distinguishes randomized pilot windows from self-initiated or anchor ratings. |
| `prompt_at`, `answer_started_at`, `answered_at` | ISO-8601 UTC + `*_ms` | Master clock timestamps linking pre-prompt eye features (`T0 = prompt_at`) to response latency. |
| `elapsed_work_sec` | Float (seconds) | Active work duration excluding pauses/breaks at `T0`. |
| `response_latency_sec` | Float (seconds) | `answer_started_at - prompt_at`. |
| `within_5min_primary` | `1` / `0` | Primary analysis validity flag (`response_latency_sec <= 300s`; prompts expire at `900s` without imputation). |
| `completion_duration_sec`, `q1_rt_ms`, `q2_rt_ms`, `q3_rt_ms` | Float (s) / Int (ms) | Empirical survey burden verification (targets: 5–8s for 2 core items, 8–12s for 3 items). |
| `snooze_count`, `last_snoozed_at` | Int / ISO-8601 | Number of times participant deferred the prompt before answering/expiring. |
| `status` | `completed`, `skipped`, `expired`, `snoozed`, `pending`, `answering` | Expired/skipped prompts are never imputed as answered. |
| `attention_raw` | Integer `1..6` (or blank) | **Q1 Thought Probe** (Zanesco et al., 2020, 2024): `1 = On-task`, `6 = Off-task`. Higher = more off-task. |
| `attention_positive_focus` | Derived `7 - attention_raw` | Convenience positive focus column for visualization; raw ordinal is always preserved in `attention_raw`. |
| `attention_status` | `answered`, `not_applicable`, `unsure`, `skipped`, `expired`, `not_shown` | Explicit missingness coding. |
| `mental_fatigue_vas` | Float `0..100` (or blank) | **Q2 Mental Fatigue VAS** (SPeCIFY 2025; Bach et al., 2026): continuous clicked coordinate, no default midpoint, no diagnostic cutoff. |
| `fatigue_frame` | `pre_prompt` / `right_now` | `pre_prompt` during work check-ins; `right_now` for session start/end anchors. |
| `task_difficulty` | Integer `1..7` (or blank) | **Q3 Perceived Task Difficulty** (Schuessler et al., 2025): `1 = Very easy`, `7 = Very difficult`. Context covariate, never combined with Q1/Q2. |
| `difficulty_status` | `answered`, `not_applicable`, `unsure`, `skipped`, `expired`, `not_shown` | Explicitly distinguishes unshown occasional items from skipped items. |
| `sleepiness_score` | Integer `1..9` (optional study toggle) | Stored separately to differentiate drowsiness from cognitive fatigue; never combined with `mental_fatigue_vas`. |
| `pre_valid_ratio`, `pre_valid_sec` | Float (`0..1`, seconds) | Valid face-facing camera coverage in the pre-prompt primary window (`T−120s..T`). Missing frames are **never** treated as closed eyes. |
| `pre_ear_30s_mean`, `pre_ear_120s_mean`, `pre_ear_std`, `pre_ear_baseline_delta` | Float | Eye Aspect Ratio (Soukupová & Čech, 2016) summaries & personal-baseline-normalized delta. |
| `pre_perclos_60s`, `pre_perclos_120s` | Float (`0..100%`) | Percentage of *valid* observation time classified as eye closure (see `eye_perclos_definition` & `eye_closure_threshold`). |
| `pre_blink_rate`, `pre_mean_blink_dur_ms`, `pre_prolonged_closures` | Float / Int | Blink frequency (`/min`), mean blink duration (`ms`), and prolonged closures (`>= 400 ms`, Abe 2023). |
| `eye_quality_flag` | `ok`, `low_valid_ratio`, `camera_off`, `no_frames` | Quality screen (`ok` requires valid ratio ≥ 50% and adequate valid seconds). |
| `answer_valid_ratio`, `answer_ear_mean`, `answer_perclos` | Float | Exploratory camera window recorded while answering (separate from primary pre-prompt window). |

---

## 2. `attune_sessions.csv`
Work session metadata: `session_id`, `participant_id`, `activity_initial`, `current_activity`, `sampling_strategy`, `active_duration_sec`, `paused_duration_sec`, `breaks_count`, `last_resume_bookmark`, `start_fatigue_anchor`, `end_fatigue_anchor`, `notes`, `is_demo`.

## 3. `attune_pvt_runs.csv`
Daily 3-minute Brief Psychomotor Vigilance Task (Basner et al., 2011): `mean_rt_ms`, `median_rt_ms`, `fastest_10pct_rt_ms`, `slowest_10pct_rt_ms`, `mean_inv_rt` (`1/RT` in `s^-1`), `lapses_355ms` (`RT >= 355 ms`), `false_starts` (`RT < 100 ms` or premature press), and full trial-level JSON (`trials_json`).

## 4. `attune_eye_samples.csv` & `attune_context_events.csv`
1 Hz derived eye telemetry samples (tagged by synchronized phase: `reserve_60s`, `primary_120s`, `answer_exploratory`, `live_preview`) and privacy-safe work-context events (`session_start`, `break_start`, `break_end`, `activity_change`, `agent_waiting`, `checkin_snoozed`, `input_cadence`, `eye_consent_granted/revoked`).
"""


def build_research_zip_bytes(db: AttuneDB, include_demo: bool = True) -> bytes:
    """Package all study CSVs, overview JSON (with variance decomposition & LOSO eval), and DATA_DICTIONARY.md."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for table in ("participants", "sessions", "checkins", "eye_samples", "context_events", "pvt_runs"):
            zf.writestr(f"attune_{table}.csv", db.export_table_csv(table, include_demo=include_demo))
        overview: Dict[str, Any] = compute_study_overview(db, include_demo=include_demo)
        zf.writestr("attune_study_overview.json", json.dumps(overview, ensure_ascii=False, indent=2))
        zf.writestr("DATA_DICTIONARY.md", generate_data_dictionary_md())
    return buf.getvalue()
