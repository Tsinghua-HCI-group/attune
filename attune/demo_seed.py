"""Realistic synthetic pilot-study dataset generator (6 participants x 6 workdays, clearly marked is_demo=1).

Mirrors the Attune Work Session Study pilot protocol (PPTX Slides 7-10):
- 6 participants (P01..P06): 2 morning, 2 evening, 2 intermediate chronotypes
- Diverse within-session trajectories (steady rise, stable/flat, late drop, evening warm-up like Participant F)
- 3 stratified windows per 2-hour session (0-25, 50-75, 95-120 min) + occasional self-initiated & start/end anchors
- Synchronized pre-prompt EAR & PERCLOS summaries, occasional missed/expired prompts, and daily PVT-B runs
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from .db import AttuneDB


PARTICIPANT_PROFILES = [
    {"id": "P01", "chronotype": "morning", "base_fatigue": 28, "slope": 36, "ear_base": 0.318, "perclos_base": 3.2, "start_hr": 9},
    {"id": "P02", "chronotype": "morning", "base_fatigue": 31, "slope": 11, "ear_base": 0.296, "perclos_base": 2.8, "start_hr": 10},
    {"id": "P03", "chronotype": "intermediate", "base_fatigue": 26, "slope": 38, "ear_base": 0.324, "perclos_base": 3.8, "start_hr": 14},
    {"id": "P04", "chronotype": "evening", "base_fatigue": 33, "slope": 48, "ear_base": 0.305, "perclos_base": 4.5, "start_hr": 19},
    {"id": "P05", "chronotype": "intermediate", "base_fatigue": 46, "slope": 28, "ear_base": 0.289, "perclos_base": 5.1, "start_hr": 15},
    {"id": "P06", "chronotype": "evening", "base_fatigue": 52, "slope": -18, "ear_base": 0.312, "perclos_base": 3.6, "start_hr": 20},
]

DEMO_ACTIVITIES = ["coding", "research_writing", "reading", "data_analysis", "ai_collab"]


def seed_pilot_demo_data(db: AttuneDB, seed: int = 2026) -> Dict[str, Any]:
    """Populate realistic 6-day pilot demo data (replaces any prior demo rows; never touches real user rows)."""
    db.clear_demo_data()
    rng = random.Random(seed)
    now = datetime.now(timezone.utc)

    created_sessions = 0
    created_checkins = 0
    created_pvt = 0

    for prof in PARTICIPANT_PROFILES:
        pid = prof["id"]
        db.ensure_participant(pid, chronotype=prof["chronotype"])
        db.set_participant_eye_consent(pid, granted=True)
        db.update_participant_calibration(
            pid,
            ear_baseline=prof["ear_base"],
            ear_closure_threshold=round(prof["ear_base"] * 0.72, 4),
            meta={"method": "demo_calibration", "calibrated": True},
        )

        for day_offset in range(6, 0, -1):
            day_dt = (now - timedelta(days=day_offset)).replace(
                hour=prof["start_hr"], minute=rng.randint(0, 20), second=0, microsecond=0
            )
            start_ms = int(day_dt.timestamp() * 1000)
            init_act = rng.choice(DEMO_ACTIVITIES[:3])
            dur_min = rng.randint(112, 138)
            dur_sec = dur_min * 60.0

            windows = [
                {"index": 1, "trigger_type": "scheduled_w1", "target_elapsed_sec": rng.randint(6 * 60, 24 * 60), "fired": True},
                {"index": 2, "trigger_type": "scheduled_w2", "target_elapsed_sec": rng.randint(52 * 60, 74 * 60), "fired": True},
                {"index": 3, "trigger_type": "scheduled_w3", "target_elapsed_sec": rng.randint(96 * 60, 118 * 60), "fired": True},
            ]

            ses = db.create_session(
                participant_id=pid,
                activity_initial=init_act,
                sampling_strategy="pilot_3_window",
                scheduled_windows=windows,
                is_demo=True,
                started_at=day_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                started_ms=start_ms,
            )
            sid = ses["session_id"]
            created_sessions += 1

            # Optional start Q2 anchor
            start_fat = round(max(5.0, min(95.0, prof["base_fatigue"] + rng.gauss(-4, 6))), 1)
            chk_start = db.create_checkin(
                session_id=sid,
                participant_id=pid,
                trigger_type="start_anchor",
                elapsed_work_sec=0.0,
                activity_at_prompt=init_act,
                fatigue_frame="right_now",
                show_q1=False,
                show_q2=True,
                show_q3=False,
                prompt_at=day_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                prompt_ms=start_ms,
                is_demo=True,
            )
            db.submit_checkin(
                chk_start["checkin_id"],
                {"status": "completed", "mental_fatigue_vas": start_fat},
                now_ms=start_ms + 7000,
                now_iso=(day_dt + timedelta(seconds=7)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            )
            created_checkins += 1

            # 3 stratified windows
            last_fat = start_fat
            for w in windows:
                el_sec = float(w["target_elapsed_sec"])
                if el_sec > dur_sec:
                    continue
                frac = min(1.0, el_sec / 7200.0)
                act = init_act if rng.random() < 0.65 else rng.choice(DEMO_ACTIVITIES)
                p_dt = day_dt + timedelta(seconds=el_sec)
                p_ms = int(p_dt.timestamp() * 1000)

                # Simulate aligned pre-prompt eye metrics
                valid_ratio = round(min(0.99, max(0.38, rng.gauss(0.86, 0.11))), 3)
                ear_drift = prof["ear_base"] * (1.0 - 0.11 * frac * (1 if prof["slope"] >= 0 else -0.4))
                pre_ear_120 = round(max(0.18, min(0.39, ear_drift + rng.gauss(0, 0.012))), 4)
                pre_ear_30 = round(max(0.18, min(0.39, pre_ear_120 + rng.gauss(0, 0.007))), 4)
                perclos_val = round(
                    max(0.5, min(32.0, prof["perclos_base"] + max(0.0, prof["slope"]) * 0.19 * frac + rng.gauss(0, 2.1))),
                    2,
                )
                eye_flag = "ok" if valid_ratio >= 0.50 else "low_valid_ratio"
                eye_summary = {
                    "pre_window_sec": 120.0,
                    "pre_valid_ratio": valid_ratio,
                    "pre_valid_sec": round(120.0 * valid_ratio, 1),
                    "pre_ear_30s_mean": pre_ear_30,
                    "pre_ear_120s_mean": pre_ear_120,
                    "pre_ear_std": round(abs(rng.gauss(0.022, 0.006)), 4),
                    "pre_perclos_60s": perclos_val,
                    "pre_perclos_120s": round(max(0.4, perclos_val + rng.gauss(0, 0.9)), 2),
                    "pre_blink_rate": round(max(8.0, rng.gauss(17.0 + 4.0 * frac, 3.0)), 1),
                    "eye_quality_flag": eye_flag,
                    "eye_algorithm": "mediapipe_facemesh_ear",
                    "eye_ear_baseline": prof["ear_base"],
                    "eye_closure_threshold": round(prof["ear_base"] * 0.72, 4),
                }

                show_q3 = rng.random() < 0.55
                chk = db.create_checkin(
                    session_id=sid,
                    participant_id=pid,
                    trigger_type=w["trigger_type"],
                    window_index=w["index"],
                    elapsed_work_sec=el_sec,
                    activity_at_prompt=act,
                    agent_stage="agent_waiting" if act == "ai_collab" and rng.random() < 0.4 else "none",
                    show_q1=True,
                    show_q2=True,
                    show_q3=show_q3,
                    eye_summary=eye_summary,
                    prompt_at=p_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                    prompt_ms=p_ms,
                    is_demo=True,
                )
                created_checkins += 1

                # Simulate ~12% expired/skipped prompts to realistically match ~13 usable out of 18 scheduled (Slide 7)
                miss_roll = rng.random()
                if miss_roll < 0.07:
                    db.mark_checkin_expired(chk["checkin_id"])
                    continue
                if miss_roll < 0.12:
                    db.submit_checkin(
                        chk["checkin_id"],
                        {"status": "skipped"},
                        now_ms=p_ms + 4000,
                        now_iso=(p_dt + timedelta(seconds=4)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                    )
                    continue

                # Response latency: mostly within 5 min (~90%), some 5-12 min
                latency_sec = rng.uniform(5.0, 140.0) if rng.random() < 0.90 else rng.uniform(310.0, 680.0)
                comp_sec = rng.uniform(7.5, 16.0) if show_q3 else rng.uniform(5.0, 10.5)
                ans_start_dt = p_dt + timedelta(seconds=latency_sec)
                ans_end_dt = ans_start_dt + timedelta(seconds=comp_sec)

                act_bonus = 6.0 if act in ("coding", "data_analysis") else (2.0 if act == "research_writing" else -2.0)
                fat = round(
                    max(4.0, min(97.0, prof["base_fatigue"] + prof["slope"] * frac + act_bonus + rng.gauss(0, 8.5))),
                    1,
                )
                last_fat = fat
                # Q1: 1 (On-task) .. 6 (Off-task), mildly correlated with fatigue
                att_raw = int(max(1, min(6, round(1.5 + (fat / 100.0) * 3.2 + rng.gauss(0, 0.9)))))
                diff_val = int(max(1, min(7, round(3.4 + (1.2 if act == "coding" else 0.4) + rng.gauss(0, 1.1))))) if show_q3 else None

                db.mark_checkin_answer_started(
                    chk["checkin_id"],
                    now_ms=int(ans_start_dt.timestamp() * 1000),
                    now_iso=ans_start_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                )
                payload: Dict[str, Any] = {
                    "status": "completed",
                    "attention_raw": att_raw,
                    "mental_fatigue_vas": fat,
                }
                if show_q3:
                    payload["task_difficulty"] = diff_val
                db.submit_checkin(
                    chk["checkin_id"],
                    payload,
                    now_ms=int(ans_end_dt.timestamp() * 1000),
                    now_iso=ans_end_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                )

            # Occasional self-initiated check-in (~35% of sessions)
            if rng.random() < 0.35:
                el_self = rng.uniform(28 * 60, 88 * 60)
                p_dt = day_dt + timedelta(seconds=el_self)
                p_ms = int(p_dt.timestamp() * 1000)
                chk_self = db.create_checkin(
                    session_id=sid,
                    participant_id=pid,
                    trigger_type="self_initiated",
                    elapsed_work_sec=el_self,
                    activity_at_prompt=init_act,
                    show_q1=True,
                    show_q2=True,
                    show_q3=False,
                    prompt_at=p_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                    prompt_ms=p_ms,
                    is_demo=True,
                )
                fat_self = round(max(15.0, min(95.0, prof["base_fatigue"] + prof["slope"] * (el_self / 7200.0) + rng.gauss(6, 7))), 1)
                db.submit_checkin(
                    chk_self["checkin_id"],
                    {
                        "status": "completed",
                        "attention_raw": int(max(1, min(6, round(2.2 + (fat_self / 100.0) * 2.8)))),
                        "mental_fatigue_vas": fat_self,
                    },
                    now_ms=p_ms + 8000,
                    now_iso=(p_dt + timedelta(seconds=8)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                )
                created_checkins += 1

            # End session + optional end anchor
            end_dt = day_dt + timedelta(seconds=dur_sec)
            end_ms = int(end_dt.timestamp() * 1000)
            db.update_session(
                sid,
                status="ended",
                ended_at=end_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                ended_ms=end_ms,
                active_duration_sec=dur_sec,
                paused_duration_sec=float(rng.randint(0, 420)),
                start_fatigue_anchor=start_fat,
                end_fatigue_anchor=last_fat,
            )

            # Daily 3-min PVT-B run after session
            pvt_start = end_dt + timedelta(minutes=2)
            pvt_end = pvt_start + timedelta(seconds=180)
            trials: List[Dict[str, Any]] = []
            base_rt = 238.0 + (last_fat * 0.85) + rng.gauss(0, 12.0)
            for idx in range(38):
                if rng.random() < 0.03:
                    trials.append({"trial": idx + 1, "isi_ms": rng.randint(1000, 4000), "rt_ms": 65.0, "status": "false_start"})
                else:
                    rt = round(max(155.0, rng.gauss(base_rt, 42.0) + (95.0 if rng.random() < (0.04 + last_fat / 900.0) else 0.0)), 1)
                    trials.append({"trial": idx + 1, "isi_ms": rng.randint(1000, 4000), "rt_ms": rt, "status": "valid"})
            db.create_pvt_run(
                participant_id=pid,
                session_id=sid,
                mode="standard_3m",
                started_at=pvt_start.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                ended_at=pvt_end.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                duration_sec=180.0,
                trials=trials,
                is_demo=True,
            )
            created_pvt += 1

    return {
        "participants": len(PARTICIPANT_PROFILES),
        "sessions": created_sessions,
        "checkins": created_checkins,
        "pvt_runs": created_pvt,
    }
