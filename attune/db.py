"""SQLite persistence layer and research data export for Attune."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DEFAULT_DB_PATH, DEFAULT_SETTINGS, QUESTION_VERSION


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def epoch_ms() -> int:
    return int(time.time() * 1000)


class AttuneDB:
    """Thread-safe local SQLite store for sessions, EMA check-ins, eye summaries, context events, and PVT-B."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._init_schema()
            self._migrate_schema()
            self._ensure_default_settings()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS participants (
                participant_id TEXT PRIMARY KEY,
                chronotype TEXT NOT NULL DEFAULT 'intermediate',
                ear_baseline REAL,
                ear_closure_threshold REAL,
                calibration_meta_json TEXT,
                eye_consent_granted INTEGER NOT NULL DEFAULT 0,
                eye_consent_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                participant_id TEXT NOT NULL,
                activity_initial TEXT NOT NULL,
                current_activity TEXT NOT NULL,
                agent_stage TEXT NOT NULL DEFAULT 'none',
                sampling_strategy TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'running', -- running | paused | ended
                started_at TEXT NOT NULL,
                started_ms INTEGER NOT NULL,
                ended_at TEXT,
                ended_ms INTEGER,
                active_duration_sec REAL NOT NULL DEFAULT 0,
                paused_duration_sec REAL NOT NULL DEFAULT 0,
                breaks_count INTEGER NOT NULL DEFAULT 0,
                last_resume_bookmark TEXT,
                last_pause_reason TEXT,
                scheduled_windows_json TEXT,
                start_fatigue_anchor REAL,
                end_fatigue_anchor REAL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                notes TEXT,
                FOREIGN KEY (participant_id) REFERENCES participants(participant_id)
            );

            CREATE TABLE IF NOT EXISTS checkins (
                checkin_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                participant_id TEXT NOT NULL,
                trigger_type TEXT NOT NULL, -- scheduled_w1 | scheduled_w2 | scheduled_w3 | random | self_initiated | agent_waiting | start_anchor | end_anchor | reverse_feedback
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
                q1_rt_ms INTEGER,
                q2_rt_ms INTEGER,
                q3_rt_ms INTEGER,
                snooze_count INTEGER NOT NULL DEFAULT 0,
                last_snoozed_at TEXT,
                within_5min_primary INTEGER, -- 1 / 0 / NULL
                status TEXT NOT NULL DEFAULT 'pending', -- pending | answering | completed | skipped | expired | snoozed
                activity_at_prompt TEXT,
                agent_stage TEXT DEFAULT 'none',
                -- Q1: 1-6 (higher = more off-task). Positive focus display = 7 - attention_raw.
                attention_raw INTEGER,
                attention_status TEXT NOT NULL DEFAULT 'not_shown', -- answered | skipped | unsure | not_applicable | not_shown
                -- Q2: 0-100 continuous VAS, no default midpoint, no diagnostic cutoff
                mental_fatigue_vas REAL,
                fatigue_status TEXT NOT NULL DEFAULT 'not_shown', -- answered | skipped | unsure | not_shown
                fatigue_frame TEXT NOT NULL DEFAULT 'pre_prompt', -- pre_prompt | right_now
                -- Q3: 1-7 occasional context covariate
                task_difficulty INTEGER,
                difficulty_status TEXT NOT NULL DEFAULT 'not_shown', -- answered | skipped | unsure | not_applicable | not_shown
                -- Optional separate study sleepiness rating (never combined with Q2)
                sleepiness_score INTEGER,
                sleepiness_status TEXT NOT NULL DEFAULT 'not_shown',
                -- Optional experimental reverse feedback (Proposal Slide 12)
                reverse_feedback_guess TEXT,
                reverse_feedback_response TEXT,
                -- Aligned pre-prompt eye signal summary (derived numeric features only; zero raw video)
                pre_window_sec REAL,
                pre_valid_ratio REAL,
                pre_valid_sec REAL,
                pre_ear_30s_mean REAL,
                pre_ear_120s_mean REAL,
                pre_ear_std REAL,
                pre_perclos_60s REAL,
                pre_perclos_120s REAL,
                pre_blink_rate REAL,
                pre_mean_blink_dur_ms REAL,
                pre_prolonged_closures INTEGER,
                pre_ear_baseline_delta REAL,
                eye_quality_flag TEXT, -- ok | low_valid_ratio | camera_off | no_frames
                eye_algorithm TEXT,
                eye_perclos_definition TEXT,
                eye_ear_baseline REAL,
                eye_closure_threshold REAL,
                -- Exploratory answer-period eye summary (Slide 9)
                answer_valid_ratio REAL,
                answer_ear_mean REAL,
                answer_perclos REAL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id),
                FOREIGN KEY (participant_id) REFERENCES participants(participant_id)
            );

            CREATE TABLE IF NOT EXISTS eye_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                checkin_id TEXT,
                participant_id TEXT NOT NULL,
                phase TEXT NOT NULL DEFAULT 'live', -- reserve_60s | primary_120s | answer_exploratory | live | calibration
                timestamp_iso TEXT NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                ear_left REAL,
                ear_right REAL,
                ear_avg REAL,
                is_valid INTEGER NOT NULL,
                is_closed INTEGER NOT NULL,
                facing_screen INTEGER NOT NULL,
                perclos_60s REAL,
                valid_sec_60s REAL,
                blink_detected INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'opencv'
            );

            CREATE TABLE IF NOT EXISTS context_events (
                event_id TEXT PRIMARY KEY,
                session_id TEXT,
                participant_id TEXT NOT NULL,
                timestamp_iso TEXT NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                elapsed_work_sec REAL NOT NULL DEFAULT 0,
                event_type TEXT NOT NULL,
                payload_json TEXT
            );

            CREATE TABLE IF NOT EXISTS pvt_runs (
                pvt_id TEXT PRIMARY KEY,
                participant_id TEXT NOT NULL,
                session_id TEXT,
                mode TEXT NOT NULL DEFAULT 'standard_3m', -- standard_3m | demo_30s
                started_at TEXT NOT NULL,
                ended_at TEXT NOT NULL,
                duration_sec REAL NOT NULL,
                trial_count INTEGER NOT NULL,
                valid_trials INTEGER NOT NULL,
                mean_rt_ms REAL,
                median_rt_ms REAL,
                fastest_10pct_rt_ms REAL,
                slowest_10pct_rt_ms REAL,
                mean_inv_rt REAL,
                lapses_355ms INTEGER NOT NULL DEFAULT 0,
                false_starts INTEGER NOT NULL DEFAULT 0,
                trials_json TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (participant_id) REFERENCES participants(participant_id)
            );

            CREATE INDEX IF NOT EXISTS idx_checkins_session ON checkins(session_id);
            CREATE INDEX IF NOT EXISTS idx_checkins_participant ON checkins(participant_id);
            CREATE INDEX IF NOT EXISTS idx_eye_samples_session_ts ON eye_samples(session_id, timestamp_ms);
            CREATE INDEX IF NOT EXISTS idx_context_events_session ON context_events(session_id, timestamp_ms);
            CREATE INDEX IF NOT EXISTS idx_pvt_participant ON pvt_runs(participant_id, started_at);
            """
        )
        self._conn.commit()

    def _migrate_schema(self) -> None:
        """Idempotently add columns introduced in v0.2+ to pre-existing SQLite databases."""
        migrations = {
            "participants": [
                ("eye_consent_granted", "INTEGER NOT NULL DEFAULT 0"),
                ("eye_consent_at", "TEXT"),
            ],
            "sessions": [
                ("breaks_count", "INTEGER NOT NULL DEFAULT 0"),
                ("last_resume_bookmark", "TEXT"),
                ("last_pause_reason", "TEXT"),
            ],
            "checkins": [
                ("q1_rt_ms", "INTEGER"),
                ("q2_rt_ms", "INTEGER"),
                ("q3_rt_ms", "INTEGER"),
                ("snooze_count", "INTEGER NOT NULL DEFAULT 0"),
                ("last_snoozed_at", "TEXT"),
                ("pre_mean_blink_dur_ms", "REAL"),
                ("pre_prolonged_closures", "INTEGER"),
                ("pre_ear_baseline_delta", "REAL"),
                ("eye_perclos_definition", "TEXT"),
            ],
        }
        for table, cols in migrations.items():
            existing = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()}
            for col_name, col_def in cols:
                if col_name not in existing:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
        self._conn.commit()

    def _ensure_default_settings(self) -> None:
        now = utc_now_iso()
        for k, v in DEFAULT_SETTINGS.items():
            self._conn.execute(
                "INSERT OR IGNORE INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (k, json.dumps(v), now),
            )
        pid = self.get_setting("participant_id", "P01")
        # Never overwrite an existing participant's recorded chronotype when reopening DB
        self.ensure_participant(pid, chronotype=None)
        self._conn.commit()

    # ---------------- Settings ----------------

    def get_settings(self) -> Dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM settings").fetchall()
            out = dict(DEFAULT_SETTINGS)
            for r in rows:
                out[r["key"]] = json.loads(r["value_json"])
            return out

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
            if row is None:
                return DEFAULT_SETTINGS.get(key, default)
            return json.loads(row["value_json"])

    def update_settings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            for k, v in patch.items():
                if k in DEFAULT_SETTINGS:
                    self._conn.execute(
                        """
                        INSERT INTO settings (key, value_json, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                        """,
                        (k, json.dumps(v), now),
                    )
            if "chronotype" in patch:
                s = self.get_settings()
                self.ensure_participant(s["participant_id"], chronotype=s["chronotype"])
            elif "participant_id" in patch:
                pid = str(patch["participant_id"])
                p_row = self.ensure_participant(pid, chronotype=None)
                # Mirror the switched participant's recorded chronotype into settings so UI reflects truth
                self._conn.execute(
                    """
                    INSERT INTO settings (key, value_json, updated_at)
                    VALUES ('chronotype', ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                    """,
                    (json.dumps(p_row.get("chronotype", "intermediate")), now),
                )
            self._conn.commit()
            return self.get_settings()

    # ---------------- Participants ----------------

    def ensure_participant(self, participant_id: str, chronotype: Optional[str] = None) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM participants WHERE participant_id = ?", (participant_id,)
            ).fetchone()
            if row is None:
                self._conn.execute(
                    """
                    INSERT INTO participants (participant_id, chronotype, created_at, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (participant_id, chronotype or "intermediate", now, now),
                )
            elif chronotype is not None and row["chronotype"] != chronotype:
                self._conn.execute(
                    "UPDATE participants SET chronotype = ?, updated_at = ? WHERE participant_id = ?",
                    (chronotype, now, participant_id),
                )
            self._conn.commit()
            return dict(
                self._conn.execute(
                    "SELECT * FROM participants WHERE participant_id = ?", (participant_id,)
                ).fetchone()
            )

    def update_participant_calibration(
        self,
        participant_id: str,
        ear_baseline: float,
        ear_closure_threshold: float,
        meta: Dict[str, Any],
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self.ensure_participant(participant_id)
            self._conn.execute(
                """
                UPDATE participants
                SET ear_baseline = ?, ear_closure_threshold = ?, calibration_meta_json = ?, updated_at = ?
                WHERE participant_id = ?
                """,
                (ear_baseline, ear_closure_threshold, json.dumps(meta), now, participant_id),
            )
            self._conn.commit()
            return dict(
                self._conn.execute(
                    "SELECT * FROM participants WHERE participant_id = ?", (participant_id,)
                ).fetchone()
            )

    def get_participant(self, participant_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM participants WHERE participant_id = ?", (participant_id,)
            ).fetchone()
            return dict(row) if row else None

    def set_participant_eye_consent(
        self,
        participant_id: str,
        granted: bool,
        purge_eye_samples: bool = False,
    ) -> Dict[str, Any]:
        """Record explicit informed consent (or revocation) for local eye-signal sensing (PDF p.3)."""
        now = utc_now_iso()
        with self._lock:
            self.ensure_participant(participant_id)
            self._conn.execute(
                """
                UPDATE participants
                SET eye_consent_granted = ?, eye_consent_at = ?, updated_at = ?
                WHERE participant_id = ?
                """,
                (1 if granted else 0, now if granted else None, now, participant_id),
            )
            purged = 0
            if not granted and purge_eye_samples:
                purged = self._conn.execute(
                    "DELETE FROM eye_samples WHERE participant_id = ?", (participant_id,)
                ).rowcount
            self._conn.commit()
            p = self.get_participant(participant_id) or {}
            p["purged_eye_samples"] = purged
            return p

    def list_participants(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM participants ORDER BY participant_id").fetchall()
            return [dict(r) for r in rows]

    # ---------------- Sessions ----------------

    def create_session(
        self,
        participant_id: str,
        activity_initial: str,
        sampling_strategy: str,
        scheduled_windows: List[Dict[str, Any]],
        agent_stage: str = "none",
        is_demo: bool = False,
        started_at: Optional[str] = None,
        started_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        sid = f"ses_{uuid.uuid4().hex[:12]}"
        now_iso = started_at or utc_now_iso()
        now_ms = started_ms if started_ms is not None else epoch_ms()
        with self._lock:
            self.ensure_participant(participant_id)
            self._conn.execute(
                """
                INSERT INTO sessions (
                    session_id, participant_id, activity_initial, current_activity,
                    agent_stage, sampling_strategy, status, started_at, started_ms,
                    scheduled_windows_json, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?, ?, ?)
                """,
                (
                    sid,
                    participant_id,
                    activity_initial,
                    activity_initial,
                    agent_stage,
                    sampling_strategy,
                    now_iso,
                    now_ms,
                    json.dumps(scheduled_windows),
                    1 if is_demo else 0,
                ),
            )
            self._conn.commit()
            return self.get_session(sid)  # type: ignore[return-value]

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["scheduled_windows"] = json.loads(d["scheduled_windows_json"] or "[]")
            return d

    def get_active_session(self, participant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            if participant_id:
                row = self._conn.execute(
                    "SELECT * FROM sessions WHERE participant_id = ? AND status IN ('running', 'paused') ORDER BY started_ms DESC LIMIT 1",
                    (participant_id,),
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT * FROM sessions WHERE status IN ('running', 'paused') ORDER BY started_ms DESC LIMIT 1"
                ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["scheduled_windows"] = json.loads(d["scheduled_windows_json"] or "[]")
            return d

    def update_session(self, session_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        allowed = {
            "current_activity",
            "agent_stage",
            "status",
            "ended_at",
            "ended_ms",
            "active_duration_sec",
            "paused_duration_sec",
            "breaks_count",
            "last_resume_bookmark",
            "last_pause_reason",
            "scheduled_windows_json",
            "start_fatigue_anchor",
            "end_fatigue_anchor",
            "notes",
        }
        updates = {}
        for k, v in fields.items():
            if k == "scheduled_windows":
                updates["scheduled_windows_json"] = json.dumps(v)
            elif k in allowed:
                updates[k] = v
        if not updates:
            return self.get_session(session_id)
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [session_id]
        with self._lock:
            self._conn.execute(f"UPDATE sessions SET {cols} WHERE session_id = ?", vals)
            self._conn.commit()
            return self.get_session(session_id)

    def list_sessions(
        self,
        participant_id: Optional[str] = None,
        include_demo: bool = True,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            clauses = []
            params: List[Any] = []
            if participant_id:
                clauses.append("participant_id = ?")
                params.append(participant_id)
            if not include_demo:
                clauses.append("is_demo = 0")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = self._conn.execute(
                f"SELECT * FROM sessions {where} ORDER BY started_ms DESC LIMIT ?",
                params + [limit],
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["scheduled_windows"] = json.loads(d["scheduled_windows_json"] or "[]")
                out.append(d)
            return out

    # ---------------- Check-ins ----------------

    def create_checkin(
        self,
        session_id: str,
        participant_id: str,
        trigger_type: str,
        elapsed_work_sec: float,
        activity_at_prompt: str,
        agent_stage: str = "none",
        window_index: Optional[int] = None,
        fatigue_frame: str = "pre_prompt",
        show_q1: bool = True,
        show_q2: bool = True,
        show_q3: bool = False,
        show_sleepiness: bool = False,
        reverse_feedback_guess: Optional[str] = None,
        eye_summary: Optional[Dict[str, Any]] = None,
        prompt_at: Optional[str] = None,
        prompt_ms: Optional[int] = None,
        is_demo: bool = False,
    ) -> Dict[str, Any]:
        cid = f"chk_{uuid.uuid4().hex[:12]}"
        now_iso = prompt_at or utc_now_iso()
        now_ms = prompt_ms if prompt_ms is not None else epoch_ms()
        eye = eye_summary or {}
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO checkins (
                    checkin_id, session_id, participant_id, trigger_type, window_index,
                    question_version, prompt_at, prompt_ms, elapsed_work_sec, status,
                    activity_at_prompt, agent_stage,
                    attention_status, fatigue_status, fatigue_frame, difficulty_status, sleepiness_status,
                    reverse_feedback_guess,
                    pre_window_sec, pre_valid_ratio, pre_valid_sec,
                    pre_ear_30s_mean, pre_ear_120s_mean, pre_ear_std,
                    pre_perclos_60s, pre_perclos_120s, pre_blink_rate,
                    pre_mean_blink_dur_ms, pre_prolonged_closures, pre_ear_baseline_delta,
                    eye_quality_flag, eye_algorithm, eye_perclos_definition, eye_ear_baseline, eye_closure_threshold,
                    is_demo
                ) VALUES (
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, 'pending',
                    ?, ?,
                    ?, ?, ?, ?, ?,
                    ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?
                )
                """,
                (
                    cid,
                    session_id,
                    participant_id,
                    trigger_type,
                    window_index,
                    QUESTION_VERSION,
                    now_iso,
                    now_ms,
                    round(elapsed_work_sec, 2),
                    activity_at_prompt,
                    agent_stage,
                    "pending" if show_q1 else "not_shown",
                    "pending" if show_q2 else "not_shown",
                    fatigue_frame,
                    "pending" if show_q3 else "not_shown",
                    "pending" if show_sleepiness else "not_shown",
                    reverse_feedback_guess,
                    eye.get("pre_window_sec"),
                    eye.get("pre_valid_ratio"),
                    eye.get("pre_valid_sec"),
                    eye.get("pre_ear_30s_mean"),
                    eye.get("pre_ear_120s_mean"),
                    eye.get("pre_ear_std"),
                    eye.get("pre_perclos_60s"),
                    eye.get("pre_perclos_120s"),
                    eye.get("pre_blink_rate"),
                    eye.get("pre_mean_blink_dur_ms"),
                    eye.get("pre_prolonged_closures"),
                    eye.get("pre_ear_baseline_delta"),
                    eye.get("eye_quality_flag"),
                    eye.get("eye_algorithm"),
                    eye.get("eye_perclos_definition"),
                    eye.get("eye_ear_baseline"),
                    eye.get("eye_closure_threshold"),
                    1 if is_demo else 0,
                ),
            )
            self._conn.commit()
            return self.get_checkin(cid)  # type: ignore[return-value]

    def get_checkin(self, checkin_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM checkins WHERE checkin_id = ?", (checkin_id,)).fetchone()
            return dict(row) if row else None

    def mark_checkin_answer_started(
        self,
        checkin_id: str,
        primary_cutoff_sec: int = 300,
        now_iso: Optional[str] = None,
        now_ms: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            existing = self.get_checkin(checkin_id)
            if not existing:
                return None
            if existing["answer_started_ms"] is not None:
                return existing
            ts_iso = now_iso or utc_now_iso()
            ts_ms = now_ms if now_ms is not None else epoch_ms()
            latency = max(0.0, (ts_ms - existing["prompt_ms"]) / 1000.0)
            within_5m = 1 if latency <= primary_cutoff_sec else 0
            self._conn.execute(
                """
                UPDATE checkins
                SET answer_started_at = ?, answer_started_ms = ?,
                    response_latency_sec = ?, within_5min_primary = ?,
                    status = 'answering'
                WHERE checkin_id = ?
                """,
                (ts_iso, ts_ms, round(latency, 2), within_5m, checkin_id),
            )
            self._conn.commit()
            return self.get_checkin(checkin_id)

    def submit_checkin(
        self,
        checkin_id: str,
        payload: Dict[str, Any],
        primary_cutoff_sec: int = 300,
        answer_eye_summary: Optional[Dict[str, Any]] = None,
        now_iso: Optional[str] = None,
        now_ms: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Persist participant responses preserving raw ordinal scores and explicit missingness codes."""
        with self._lock:
            existing = self.get_checkin(checkin_id)
            if not existing:
                return None

            ts_iso = now_iso or utc_now_iso()
            ts_ms = now_ms if now_ms is not None else epoch_ms()

            start_ms = existing["answer_started_ms"]
            start_iso = existing["answer_started_at"]
            if start_ms is None:
                start_ms = payload.get("answer_started_ms") or ts_ms
                start_iso = payload.get("answer_started_at") or ts_iso

            latency = max(0.0, (start_ms - existing["prompt_ms"]) / 1000.0)
            completion_dur = max(0.0, (ts_ms - start_ms) / 1000.0)
            within_5m = 1 if latency <= primary_cutoff_sec else 0

            status = payload.get("status", "completed")
            if status not in ("completed", "skipped", "expired", "snoozed"):
                status = "completed"

            # Q1: Attention (1-6, higher = more off-task)
            att_raw = payload.get("attention_raw")
            att_status = payload.get("attention_status", existing["attention_status"])
            if att_raw is not None:
                att_val = int(att_raw)
                if not 1 <= att_val <= 6:
                    raise ValueError("attention_raw must be an integer between 1 and 6")
                att_raw = att_val
                att_status = "answered"
            elif att_status == "pending":
                att_status = "skipped"

            # Q2: Mental Fatigue VAS (0-100 continuous, no default midpoint)
            fat_vas = payload.get("mental_fatigue_vas")
            fat_status = payload.get("fatigue_status", existing["fatigue_status"])
            if fat_vas is not None:
                fat_val = float(fat_vas)
                if not 0.0 <= fat_val <= 100.0:
                    raise ValueError("mental_fatigue_vas must be between 0 and 100")
                fat_vas = round(fat_val, 2)
                fat_status = "answered"
            elif fat_status == "pending":
                fat_status = "skipped"

            # Q3: Task Difficulty (1-7, occasional covariate)
            diff_val = payload.get("task_difficulty")
            diff_status = payload.get("difficulty_status", existing["difficulty_status"])
            if diff_val is not None:
                d_int = int(diff_val)
                if not 1 <= d_int <= 7:
                    raise ValueError("task_difficulty must be an integer between 1 and 7")
                diff_val = d_int
                diff_status = "answered"
            elif diff_status == "pending":
                diff_status = "skipped"

            # Optional separate Sleepiness (1-9, study mode only)
            slp_val = payload.get("sleepiness_score")
            slp_status = payload.get("sleepiness_status", existing["sleepiness_status"])
            if slp_val is not None:
                s_int = int(slp_val)
                if not 1 <= s_int <= 9:
                    raise ValueError("sleepiness_score must be between 1 and 9")
                slp_val = s_int
                slp_status = "answered"
            elif slp_status == "pending":
                slp_status = "skipped"

            rf_resp = payload.get("reverse_feedback_response")
            activity = payload.get("activity_at_prompt", existing["activity_at_prompt"])
            agent_stage = payload.get("agent_stage", existing["agent_stage"])
            q1_rt_ms = int(payload["q1_rt_ms"]) if payload.get("q1_rt_ms") is not None else existing.get("q1_rt_ms")
            q2_rt_ms = int(payload["q2_rt_ms"]) if payload.get("q2_rt_ms") is not None else existing.get("q2_rt_ms")
            q3_rt_ms = int(payload["q3_rt_ms"]) if payload.get("q3_rt_ms") is not None else existing.get("q3_rt_ms")
            ans_eye = answer_eye_summary or {}

            self._conn.execute(
                """
                UPDATE checkins
                SET answer_started_at = ?, answer_started_ms = ?,
                    answered_at = ?, answered_ms = ?,
                    response_latency_sec = ?, completion_duration_sec = ?,
                    q1_rt_ms = ?, q2_rt_ms = ?, q3_rt_ms = ?,
                    within_5min_primary = ?, status = ?,
                    activity_at_prompt = ?, agent_stage = ?,
                    attention_raw = ?, attention_status = ?,
                    mental_fatigue_vas = ?, fatigue_status = ?,
                    task_difficulty = ?, difficulty_status = ?,
                    sleepiness_score = ?, sleepiness_status = ?,
                    reverse_feedback_response = ?,
                    answer_valid_ratio = COALESCE(?, answer_valid_ratio),
                    answer_ear_mean = COALESCE(?, answer_ear_mean),
                    answer_perclos = COALESCE(?, answer_perclos)
                WHERE checkin_id = ?
                """,
                (
                    start_iso,
                    start_ms,
                    ts_iso,
                    ts_ms,
                    round(latency, 2),
                    round(completion_dur, 2),
                    q1_rt_ms,
                    q2_rt_ms,
                    q3_rt_ms,
                    within_5m if status == "completed" else 0,
                    status,
                    activity,
                    agent_stage,
                    att_raw,
                    att_status,
                    fat_vas,
                    fat_status,
                    diff_val,
                    diff_status,
                    slp_val,
                    slp_status,
                    rf_resp,
                    ans_eye.get("answer_valid_ratio"),
                    ans_eye.get("answer_ear_mean"),
                    ans_eye.get("answer_perclos"),
                    checkin_id,
                ),
            )

            # Mirror start/end fatigue anchors onto session row for convenient lookup
            if existing["trigger_type"] == "start_anchor" and fat_vas is not None:
                self._conn.execute(
                    "UPDATE sessions SET start_fatigue_anchor = ? WHERE session_id = ?",
                    (fat_vas, existing["session_id"]),
                )
            elif existing["trigger_type"] == "end_anchor" and fat_vas is not None:
                self._conn.execute(
                    "UPDATE sessions SET end_fatigue_anchor = ? WHERE session_id = ?",
                    (fat_vas, existing["session_id"]),
                )

            self._conn.commit()
            return self.get_checkin(checkin_id)

    def mark_checkin_snoozed(self, checkin_id: str, now_iso: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            existing = self.get_checkin(checkin_id)
            if not existing:
                return None
            ts_iso = now_iso or utc_now_iso()
            self._conn.execute(
                """
                UPDATE checkins
                SET status = 'snoozed', snooze_count = COALESCE(snooze_count, 0) + 1, last_snoozed_at = ?
                WHERE checkin_id = ?
                """,
                (ts_iso, checkin_id),
            )
            self._conn.commit()
            return self.get_checkin(checkin_id)

    def mark_checkin_pending(self, checkin_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            existing = self.get_checkin(checkin_id)
            if not existing or existing["status"] != "snoozed":
                return existing
            self._conn.execute(
                "UPDATE checkins SET status = 'pending' WHERE checkin_id = ?",
                (checkin_id,),
            )
            self._conn.commit()
            return self.get_checkin(checkin_id)

    def mark_checkin_expired(self, checkin_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            existing = self.get_checkin(checkin_id)
            if not existing or existing["status"] not in ("pending", "snoozed"):
                return existing
            self._conn.execute(
                """
                UPDATE checkins
                SET status = 'expired',
                    within_5min_primary = 0,
                    attention_status = CASE WHEN attention_status='pending' THEN 'expired' ELSE attention_status END,
                    fatigue_status = CASE WHEN fatigue_status='pending' THEN 'expired' ELSE fatigue_status END,
                    difficulty_status = CASE WHEN difficulty_status='pending' THEN 'expired' ELSE difficulty_status END,
                    sleepiness_status = CASE WHEN sleepiness_status='pending' THEN 'expired' ELSE sleepiness_status END
                WHERE checkin_id = ?
                """,
                (checkin_id,),
            )
            self._conn.commit()
            return self.get_checkin(checkin_id)

    def list_checkins(
        self,
        participant_id: Optional[str] = None,
        session_id: Optional[str] = None,
        include_demo: bool = True,
        limit: int = 500,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            clauses = []
            params: List[Any] = []
            if participant_id:
                clauses.append("participant_id = ?")
                params.append(participant_id)
            if session_id:
                clauses.append("session_id = ?")
                params.append(session_id)
            if not include_demo:
                clauses.append("is_demo = 0")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = self._conn.execute(
                f"SELECT * FROM checkins {where} ORDER BY prompt_ms ASC LIMIT ?",
                params + [limit],
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------------- Eye Samples ----------------

    def add_eye_sample(
        self,
        participant_id: str,
        session_id: Optional[str],
        phase: str,
        ear_left: Optional[float],
        ear_right: Optional[float],
        ear_avg: Optional[float],
        is_valid: bool,
        is_closed: bool,
        facing_screen: bool,
        perclos_60s: Optional[float],
        valid_sec_60s: float,
        blink_detected: bool = False,
        source: str = "opencv",
        checkin_id: Optional[str] = None,
        timestamp_ms: Optional[int] = None,
        timestamp_iso: Optional[str] = None,
    ) -> None:
        ts_iso = timestamp_iso or utc_now_iso()
        ts_ms = timestamp_ms if timestamp_ms is not None else epoch_ms()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO eye_samples (
                    session_id, checkin_id, participant_id, phase,
                    timestamp_iso, timestamp_ms, ear_left, ear_right, ear_avg,
                    is_valid, is_closed, facing_screen, perclos_60s, valid_sec_60s,
                    blink_detected, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    checkin_id,
                    participant_id,
                    phase,
                    ts_iso,
                    ts_ms,
                    ear_left,
                    ear_right,
                    ear_avg,
                    1 if is_valid else 0,
                    1 if is_closed else 0,
                    1 if facing_screen else 0,
                    perclos_60s,
                    round(valid_sec_60s, 2),
                    1 if blink_detected else 0,
                    source,
                ),
            )
            self._conn.commit()

    def get_eye_samples_window(
        self,
        session_id: str,
        start_ms: int,
        end_ms: int,
        phase: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            if phase:
                rows = self._conn.execute(
                    """
                    SELECT * FROM eye_samples
                    WHERE session_id = ? AND timestamp_ms >= ? AND timestamp_ms <= ? AND phase = ?
                    ORDER BY timestamp_ms ASC
                    """,
                    (session_id, start_ms, end_ms, phase),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT * FROM eye_samples
                    WHERE session_id = ? AND timestamp_ms >= ? AND timestamp_ms <= ?
                    ORDER BY timestamp_ms ASC
                    """,
                    (session_id, start_ms, end_ms),
                ).fetchall()
            return [dict(r) for r in rows]

    # ---------------- Work Context Events ----------------

    def add_context_event(
        self,
        participant_id: str,
        event_type: str,
        session_id: Optional[str] = None,
        elapsed_work_sec: float = 0.0,
        payload: Optional[Dict[str, Any]] = None,
        timestamp_ms: Optional[int] = None,
        timestamp_iso: Optional[str] = None,
    ) -> Dict[str, Any]:
        eid = f"evt_{uuid.uuid4().hex[:12]}"
        ts_iso = timestamp_iso or utc_now_iso()
        ts_ms = timestamp_ms if timestamp_ms is not None else epoch_ms()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO context_events (
                    event_id, session_id, participant_id, timestamp_iso, timestamp_ms,
                    elapsed_work_sec, event_type, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eid,
                    session_id,
                    participant_id,
                    ts_iso,
                    ts_ms,
                    round(elapsed_work_sec, 2),
                    event_type,
                    json.dumps(payload or {}),
                ),
            )
            self._conn.commit()
            return {
                "event_id": eid,
                "session_id": session_id,
                "participant_id": participant_id,
                "timestamp_iso": ts_iso,
                "timestamp_ms": ts_ms,
                "elapsed_work_sec": round(elapsed_work_sec, 2),
                "event_type": event_type,
                "payload": payload or {},
            }

    def list_context_events(
        self,
        session_id: Optional[str] = None,
        participant_id: Optional[str] = None,
        limit: int = 300,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            clauses = []
            params: List[Any] = []
            if session_id:
                clauses.append("session_id = ?")
                params.append(session_id)
            if participant_id:
                clauses.append("participant_id = ?")
                params.append(participant_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = self._conn.execute(
                f"SELECT * FROM context_events {where} ORDER BY timestamp_ms DESC LIMIT ?",
                params + [limit],
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["payload"] = json.loads(d["payload_json"] or "{}")
                out.append(d)
            return out

    # ---------------- PVT-B Runs ----------------

    def create_pvt_run(
        self,
        participant_id: str,
        session_id: Optional[str],
        mode: str,
        started_at: str,
        ended_at: str,
        duration_sec: float,
        trials: List[Dict[str, Any]],
        is_demo: bool = False,
    ) -> Dict[str, Any]:
        """Compute standard Basner et al. (2011) PVT-B metrics and persist."""
        pid = f"pvt_{uuid.uuid4().hex[:12]}"
        valid_rts = sorted(
            float(t["rt_ms"])
            for t in trials
            if t.get("status") == "valid" and t.get("rt_ms") is not None and float(t["rt_ms"]) >= 100.0
        )
        false_starts = sum(
            1
            for t in trials
            if t.get("status") == "false_start" or (t.get("rt_ms") is not None and float(t["rt_ms"]) < 100.0)
        )
        lapses = sum(1 for rt in valid_rts if rt >= 355.0)
        n_valid = len(valid_rts)
        if n_valid > 0:
            mean_rt = round(sum(valid_rts) / n_valid, 2)
            mid = n_valid // 2
            median_rt = round(
                valid_rts[mid] if n_valid % 2 == 1 else (valid_rts[mid - 1] + valid_rts[mid]) / 2.0, 2
            )
            k10 = max(1, int(round(n_valid * 0.1)))
            fastest_10 = round(sum(valid_rts[:k10]) / k10, 2)
            slowest_10 = round(sum(valid_rts[-k10:]) / k10, 2)
            # Reciprocal response time (1/RT in seconds^-1)
            mean_inv_rt = round(sum(1000.0 / rt for rt in valid_rts) / n_valid, 4)
        else:
            mean_rt = median_rt = fastest_10 = slowest_10 = mean_inv_rt = None

        with self._lock:
            self.ensure_participant(participant_id)
            self._conn.execute(
                """
                INSERT INTO pvt_runs (
                    pvt_id, participant_id, session_id, mode, started_at, ended_at,
                    duration_sec, trial_count, valid_trials, mean_rt_ms, median_rt_ms,
                    fastest_10pct_rt_ms, slowest_10pct_rt_ms, mean_inv_rt,
                    lapses_355ms, false_starts, trials_json, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    participant_id,
                    session_id,
                    mode,
                    started_at,
                    ended_at,
                    round(duration_sec, 2),
                    len(trials),
                    n_valid,
                    mean_rt,
                    median_rt,
                    fastest_10,
                    slowest_10,
                    mean_inv_rt,
                    lapses,
                    false_starts,
                    json.dumps(trials),
                    1 if is_demo else 0,
                ),
            )
            self._conn.commit()
            return self.get_pvt_run(pid)  # type: ignore[return-value]

    def get_pvt_run(self, pvt_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM pvt_runs WHERE pvt_id = ?", (pvt_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["trials"] = json.loads(d["trials_json"] or "[]")
            return d

    def list_pvt_runs(
        self,
        participant_id: Optional[str] = None,
        include_demo: bool = True,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            clauses = []
            params: List[Any] = []
            if participant_id:
                clauses.append("participant_id = ?")
                params.append(participant_id)
            if not include_demo:
                clauses.append("is_demo = 0")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = self._conn.execute(
                f"SELECT * FROM pvt_runs {where} ORDER BY started_at DESC LIMIT ?",
                params + [limit],
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["trials"] = json.loads(d["trials_json"] or "[]")
                out.append(d)
            return out

    # ---------------- Reset & Research Export ----------------

    def clear_demo_data(self) -> Dict[str, int]:
        with self._lock:
            c1 = self._conn.execute("DELETE FROM checkins WHERE is_demo = 1").rowcount
            c2 = self._conn.execute("DELETE FROM pvt_runs WHERE is_demo = 1").rowcount
            demo_sessions = [
                r["session_id"] for r in self._conn.execute("SELECT session_id FROM sessions WHERE is_demo = 1").fetchall()
            ]
            c3 = 0
            c4 = 0
            for sid in demo_sessions:
                c3 += self._conn.execute("DELETE FROM eye_samples WHERE session_id = ?", (sid,)).rowcount
                c4 += self._conn.execute("DELETE FROM context_events WHERE session_id = ?", (sid,)).rowcount
            c5 = self._conn.execute("DELETE FROM sessions WHERE is_demo = 1").rowcount
            self._conn.commit()
            return {"sessions": c5, "checkins": c1, "pvt_runs": c2, "eye_samples": c3, "context_events": c4}

    def export_table_csv(self, table: str, include_demo: bool = True) -> str:
        allowed = {"sessions", "checkins", "eye_samples", "context_events", "pvt_runs", "participants"}
        if table not in allowed:
            raise ValueError(f"Unsupported export table: {table}")
        with self._lock:
            has_demo_col = table in {"sessions", "checkins", "pvt_runs"}
            query = f"SELECT * FROM {table}"
            if not include_demo and has_demo_col:
                query += " WHERE is_demo = 0"
            cur = self._conn.execute(query)
            cols = [desc[0] for desc in cur.description]
            rows = cur.fetchall()
        buf = io.StringIO()
        writer = csv.writer(buf)
        extra_cols = ["attention_positive_focus"] if table == "checkins" else []
        writer.writerow(cols + extra_cols)
        for r in rows:
            vals = [r[c] for c in cols]
            if table == "checkins":
                att_raw = r["attention_raw"]
                vals.append(7 - att_raw if att_raw is not None else "")
            writer.writerow(vals)
        return buf.getvalue()

    def export_all_json(self, include_demo: bool = True) -> Dict[str, Any]:
        return {
            "exported_at": utc_now_iso(),
            "question_version": QUESTION_VERSION,
            "participants": self.list_participants(),
            "sessions": self.list_sessions(include_demo=include_demo, limit=10000),
            "checkins": self.list_checkins(include_demo=include_demo, limit=50000),
            "pvt_runs": self.list_pvt_runs(include_demo=include_demo, limit=10000),
            "context_events": self.list_context_events(limit=50000),
        }

    def get_diagnostics(self) -> Dict[str, Any]:
        """Run SQLite integrity check and table/orphan diagnostics for pilot study QA."""
        with self._lock:
            integrity = self._conn.execute("PRAGMA integrity_check").fetchone()[0]
            journal_mode = self._conn.execute("PRAGMA journal_mode").fetchone()[0]
            counts = {}
            for tbl in ("participants", "sessions", "checkins", "eye_samples", "context_events", "pvt_runs"):
                counts[tbl] = int(self._conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
            orphaned_answering = int(
                self._conn.execute("SELECT COUNT(*) FROM checkins WHERE status = 'answering'").fetchone()[0]
            )
            size_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
            return {
                "sqlite_integrity": integrity,
                "journal_mode": journal_mode,
                "db_size_kb": round(size_bytes / 1024.0, 1),
                "table_counts": counts,
                "orphaned_answering_checkins": orphaned_answering,
            }
