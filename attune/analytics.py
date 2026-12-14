"""Analytics, Personal Fatigue Profile, Personal Fatigue Timetable, and Pilot Feasibility metrics."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy import stats as scipy_stats

from .config import ACTIVITIES
from .db import AttuneDB


ACTIVITY_META = {a["id"]: a for a in ACTIVITIES}

TIMETABLE_BANDS: List[Tuple[str, int, int]] = [
    ("0–25 min", 0, 25),
    ("25–50 min", 25, 50),
    ("50–75 min", 50, 75),
    ("75–95 min", 75, 95),
    ("95–120 min", 95, 120),
    ("120+ min", 120, 9999),
]


def _safe_corr(xs: List[float], ys: List[float]) -> Dict[str, Any]:
    n = len(xs)
    if n < 3:
        return {"n": n, "spearman_r": None, "spearman_p": None, "pearson_r": None, "note": "insufficient_n"}
    if float(np.std(xs)) < 1e-9 or float(np.std(ys)) < 1e-9:
        return {"n": n, "spearman_r": None, "spearman_p": None, "pearson_r": None, "note": "zero_variance"}
    sr, sp = scipy_stats.spearmanr(xs, ys)
    pr, _ = scipy_stats.pearsonr(xs, ys)
    return {
        "n": n,
        "spearman_r": round(float(sr), 3) if not math.isnan(sr) else None,
        "spearman_p": round(float(sp), 4) if not math.isnan(sp) else None,
        "pearson_r": round(float(pr), 3) if not math.isnan(pr) else None,
        "note": "exploratory_small_n" if n < 10 else "exploratory",
    }


def compute_mini_insights(db: AttuneDB, participant_id: Optional[str] = None, include_demo: bool = True) -> Dict[str, Any]:
    """Compute compact KPIs and trend series for Card 05 (Mini Insights)."""
    sessions = db.list_sessions(participant_id=participant_id, include_demo=include_demo, limit=200)
    checkins = db.list_checkins(participant_id=participant_id, include_demo=include_demo, limit=500)

    total_focus_sec = sum(float(s.get("active_duration_sec") or 0.0) for s in sessions)
    completed = [c for c in checkins if c["status"] == "completed"]

    # Build recent trend points (latest 10 completed check-ins that have fatigue or attention)
    trend_points = []
    for c in completed[-12:]:
        att_raw = c.get("attention_raw")
        pos_focus = (7 - att_raw) if att_raw is not None else None
        trend_points.append(
            {
                "checkin_id": c["checkin_id"],
                "session_id": c["session_id"],
                "prompt_at": c["prompt_at"],
                "elapsed_min": round(float(c.get("elapsed_work_sec") or 0.0) / 60.0, 1),
                "mental_fatigue_vas": c.get("mental_fatigue_vas"),
                "attention_raw": att_raw,
                "attention_positive_focus": pos_focus,
                "task_difficulty": c.get("task_difficulty"),
                "activity": c.get("activity_at_prompt"),
                "trigger_type": c.get("trigger_type"),
                "pre_ear_120s_mean": c.get("pre_ear_120s_mean"),
                "pre_perclos_60s": c.get("pre_perclos_60s"),
            }
        )

    return {
        "participant_id": participant_id,
        "total_focus_sec": round(total_focus_sec, 1),
        "session_count": len(sessions),
        "completed_checkins": len(completed),
        "total_checkins": len(checkins),
        "trend": trend_points,
    }


def compute_personal_fatigue_profile(
    db: AttuneDB,
    participant_id: str,
    include_demo: bool = True,
) -> Dict[str, Any]:
    """Full personal profile: elapsed-time scatter, Personal Fatigue Timetable, multimodal associations, and feasibility."""
    sessions = db.list_sessions(participant_id=participant_id, include_demo=include_demo, limit=500)
    checkins = db.list_checkins(participant_id=participant_id, include_demo=include_demo, limit=2000)
    pvt_runs = db.list_pvt_runs(participant_id=participant_id, include_demo=include_demo, limit=200)

    completed = [c for c in checkins if c["status"] == "completed"]
    scheduled = [
        c for c in checkins if str(c.get("trigger_type", "")).startswith("scheduled_") or c.get("trigger_type") == "random"
    ]
    scheduled_completed = [c for c in scheduled if c["status"] == "completed"]
    primary_5m = [c for c in scheduled_completed if c.get("within_5min_primary") == 1]

    # 1. Scatter observations (elapsed work time vs separate constructs: Mental Fatigue 0-100, Focus 7-raw, Difficulty 1-7)
    observations = []
    for c in completed:
        att_raw = c.get("attention_raw")
        act = c.get("activity_at_prompt") or "other"
        observations.append(
            {
                "checkin_id": c["checkin_id"],
                "session_id": c["session_id"],
                "prompt_at": c["prompt_at"],
                "elapsed_min": round(float(c.get("elapsed_work_sec") or 0.0) / 60.0, 1),
                "mental_fatigue_vas": c.get("mental_fatigue_vas"),
                "attention_raw": att_raw,
                "attention_positive_focus": (7 - att_raw) if att_raw is not None else None,
                "task_difficulty": c.get("task_difficulty"),
                "sleepiness_score": c.get("sleepiness_score"),
                "activity": act,
                "activity_color": ACTIVITY_META.get(act, {}).get("color", "#64748B"),
                "trigger_type": c.get("trigger_type"),
                "is_self_initiated": c.get("trigger_type") == "self_initiated",
                "within_5min_primary": c.get("within_5min_primary"),
                "pre_ear_120s_mean": c.get("pre_ear_120s_mean"),
                "pre_perclos_60s": c.get("pre_perclos_60s"),
                "pre_valid_ratio": c.get("pre_valid_ratio"),
                "eye_quality_flag": c.get("eye_quality_flag"),
            }
        )

    # 2. Personal Fatigue Timetable bands (Slide 13 — with explicit coverage & uncertainty)
    # Use overall participant mean as relative personal reference (NO universal clinical cutoff!)
    all_fatigues = [o["mental_fatigue_vas"] for o in observations if o["mental_fatigue_vas"] is not None]
    personal_mean_fatigue = float(np.mean(all_fatigues)) if all_fatigues else None

    timetable = []
    for label, start_m, end_m in TIMETABLE_BANDS:
        band_obs = [
            o
            for o in observations
            if o["mental_fatigue_vas"] is not None and start_m <= o["elapsed_min"] < end_m
        ]
        f_vals = [float(o["mental_fatigue_vas"]) for o in band_obs]
        att_vals = [float(o["attention_positive_focus"]) for o in band_obs if o["attention_positive_focus"] is not None]
        perclos_vals = [float(o["pre_perclos_60s"]) for o in band_obs if o["pre_perclos_60s"] is not None]
        n_obs = len(f_vals)
        n_ses = len({o["session_id"] for o in band_obs})

        if n_obs == 0:
            mean_f = median_f = iqr_f = sd_f = None
        else:
            mean_f = round(float(np.mean(f_vals)), 1)
            median_f = round(float(np.median(f_vals)), 1)
            q25, q75 = np.percentile(f_vals, [25, 75])
            iqr_f = round(float(q75 - q25), 1)
            sd_f = round(float(np.std(f_vals, ddof=1)), 1) if n_obs >= 2 else 0.0

        if n_obs < 3:
            coverage = "insufficient"
            suggestion_key = "insufficient_data"
            suggestion_en = "Insufficient observations — collect more sessions before planning around this band."
            suggestion_zh = "样本不足，需更多工作时段数据后再生成个人参考。"
        else:
            coverage = "preliminary" if n_obs < 6 else "emerging"
            delta = (mean_f - personal_mean_fatigue) if (mean_f is not None and personal_mean_fatigue is not None) else 0.0
            if delta <= -6.0 or (mean_f is not None and mean_f < 38.0):
                suggestion_key = "deep_work"
                suggestion_en = "Relatively lower fatigue — potential window for demanding work."
                suggestion_zh = "相对低疲劳时段 — 适合优先安排高难度深度工作。"
            elif delta >= 8.0 or (mean_f is not None and mean_f >= 62.0):
                suggestion_key = "consider_break"
                suggestion_en = "Relatively higher fatigue — consider a lighter task or break at a natural boundary."
                suggestion_zh = "相对高疲劳时段 — 可在任务自然停顿点考虑休息或切换轻任务。"
            else:
                suggestion_key = "review_context"
                suggestion_en = "Moderate / variable fatigue — review task difficulty and current context."
                suggestion_zh = "中等或波动时段 — 结合当前任务难度与进度自主调节。"

        timetable.append(
            {
                "band": label,
                "start_min": start_m,
                "end_min": end_m if end_m < 9999 else None,
                "n_obs": n_obs,
                "n_sessions": n_ses,
                "coverage": coverage,
                "fatigue_mean": mean_f,
                "fatigue_median": median_f,
                "fatigue_sd": sd_f,
                "fatigue_iqr": iqr_f,
                "focus_mean": round(float(np.mean(att_vals)), 2) if att_vals else None,
                "perclos_mean": round(float(np.mean(perclos_vals)), 2) if perclos_vals else None,
                "suggestion_key": suggestion_key,
                "suggestion_en": suggestion_en,
                "suggestion_zh": suggestion_zh,
            }
        )

    # 3. Within-person exploratory multimodal associations (never conflating fatigue vs sleepiness)
    def pairs(x_key: str, y_key: str) -> Tuple[List[float], List[float]]:
        xs, ys = [], []
        for o in observations:
            xv, yv = o.get(x_key), o.get(y_key)
            if xv is not None and yv is not None:
                xs.append(float(xv))
                ys.append(float(yv))
        return xs, ys

    associations = {
        "elapsed_min_vs_fatigue": _safe_corr(*pairs("elapsed_min", "mental_fatigue_vas")),
        "perclos_60s_vs_fatigue": _safe_corr(*pairs("pre_perclos_60s", "mental_fatigue_vas")),
        "ear_120s_vs_fatigue": _safe_corr(*pairs("pre_ear_120s_mean", "mental_fatigue_vas")),
        "perclos_60s_vs_attention_raw": _safe_corr(*pairs("pre_perclos_60s", "attention_raw")),
        "difficulty_vs_fatigue": _safe_corr(*pairs("task_difficulty", "mental_fatigue_vas")),
        "perclos_60s_vs_sleepiness": _safe_corr(*pairs("pre_perclos_60s", "sleepiness_score")),
    }

    # 4. Pilot Feasibility & Burden Metrics (Slides 2, 7, 9)
    latencies = [float(c["response_latency_sec"]) for c in scheduled_completed if c.get("response_latency_sec") is not None]
    comp_durs = [float(c["completion_duration_sec"]) for c in completed if c.get("completion_duration_sec") is not None]
    valid_ratios = [float(c["pre_valid_ratio"]) for c in scheduled if c.get("pre_valid_ratio") is not None]

    feasibility = {
        "sessions_recorded": len(sessions),
        "total_work_hours": round(sum(float(s.get("active_duration_sec") or 0.0) for s in sessions) / 3600.0, 2),
        "scheduled_prompts": len(scheduled),
        "scheduled_completed": len(scheduled_completed),
        "completion_rate_pct": round(100.0 * len(scheduled_completed) / len(scheduled), 1) if scheduled else None,
        "within_5min_primary_count": len(primary_5m),
        "within_5min_primary_pct": round(100.0 * len(primary_5m) / len(scheduled_completed), 1) if scheduled_completed else None,
        "expired_count": sum(1 for c in checkins if c["status"] == "expired"),
        "skipped_count": sum(1 for c in checkins if c["status"] == "skipped"),
        "self_initiated_count": sum(1 for c in completed if c.get("trigger_type") == "self_initiated"),
        "median_response_latency_sec": round(float(np.median(latencies)), 1) if latencies else None,
        "median_completion_sec": round(float(np.median(comp_durs)), 1) if comp_durs else None,
        "mean_camera_valid_ratio_pct": round(100.0 * float(np.mean(valid_ratios)), 1) if valid_ratios else None,
        "usable_multimodal_obs": sum(
            1
            for c in scheduled_completed
            if c.get("within_5min_primary") == 1
            and c.get("mental_fatigue_vas") is not None
            and c.get("eye_quality_flag") == "ok"
        ),
        "pvt_runs_count": len(pvt_runs),
    }

    # 5. Activity breakdown
    activity_summary = []
    for a in ACTIVITIES:
        aid = a["id"]
        a_obs = [o for o in observations if o["activity"] == aid and o["mental_fatigue_vas"] is not None]
        if a_obs:
            activity_summary.append(
                {
                    "activity": aid,
                    "en": a["en"],
                    "zh": a["zh"],
                    "color": a["color"],
                    "n": len(a_obs),
                    "fatigue_mean": round(float(np.mean([o["mental_fatigue_vas"] for o in a_obs])), 1),
                    "difficulty_mean": round(
                        float(np.mean([o["task_difficulty"] for o in a_obs if o["task_difficulty"] is not None])), 1
                    )
                    if any(o["task_difficulty"] is not None for o in a_obs)
                    else None,
                }
            )

    return {
        "participant_id": participant_id,
        "personal_mean_fatigue": round(personal_mean_fatigue, 1) if personal_mean_fatigue is not None else None,
        "observations": observations,
        "timetable": timetable,
        "associations": associations,
        "feasibility": feasibility,
        "activity_summary": activity_summary,
        "pvt_runs": [
            {k: v for k, v in r.items() if k != "trials_json"}
            for r in pvt_runs[:20]
        ],
        "disclaimer": {
            "en": "Exploratory personal pattern only — no universal fatigue stages or validated clinical break thresholds.",
            "zh": "仅作个人探索性节奏参考，不代表通用疲劳阶段或临床诊断阈值。",
        },
    }


def compute_study_overview(db: AttuneDB, include_demo: bool = True) -> Dict[str, Any]:
    """Cross-participant pilot study overview (mirrors Slide 10 multi-participant grid)."""
    participants = db.list_participants()
    cohort = []
    for p in participants:
        pid = p["participant_id"]
        prof = compute_personal_fatigue_profile(db, pid, include_demo=include_demo)
        if prof["feasibility"]["sessions_recorded"] > 0 or prof["observations"]:
            cohort.append(
                {
                    "participant_id": pid,
                    "chronotype": p.get("chronotype", "intermediate"),
                    "ear_baseline": p.get("ear_baseline"),
                    "feasibility": prof["feasibility"],
                    "observations": prof["observations"],
                }
            )
    return {
        "participant_count": len(cohort),
        "total_sessions": sum(c["feasibility"]["sessions_recorded"] for c in cohort),
        "total_scheduled_prompts": sum(c["feasibility"]["scheduled_prompts"] for c in cohort),
        "total_usable_multimodal_obs": sum(c["feasibility"]["usable_multimodal_obs"] for c in cohort),
        "cohort": cohort,
    }
