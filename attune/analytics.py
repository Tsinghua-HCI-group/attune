"""Analytics, Personal Fatigue Profile, Personal Fatigue Timetable, and Pilot Feasibility metrics."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy import stats as scipy_stats
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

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


def compute_variance_decomposition(observations: List[Dict[str, Any]], value_key: str = "mental_fatigue_vas") -> Dict[str, Any]:
    """Descriptive separation of between-person, between-session, and within-session variation (Slide 10)."""
    valid = [o for o in observations if o.get(value_key) is not None and o.get("session_id")]
    if len(valid) < 4:
        return {
            "status": "insufficient_data",
            "n_observations": len(valid),
            "n_sessions": len({o["session_id"] for o in valid}),
            "n_participants": len({o.get("participant_id", "single") for o in valid}),
            "between_person_sd": None,
            "between_session_sd": None,
            "within_session_sd": None,
            "var_share_pct": None,
        }

    all_vals = [float(o[value_key]) for o in valid]
    grand_mean = float(np.mean(all_vals))
    total_sd = float(np.std(all_vals, ddof=1))

    # Group by participant -> session
    by_person: Dict[str, Dict[str, List[float]]] = {}
    for o in valid:
        pid = str(o.get("participant_id") or "single")
        sid = str(o["session_id"])
        by_person.setdefault(pid, {}).setdefault(sid, []).append(float(o[value_key]))

    person_means = [float(np.mean([v for s_vals in ses_map.values() for v in s_vals])) for ses_map in by_person.values()]
    between_person_var = float(np.var(person_means, ddof=1)) if len(person_means) >= 2 else 0.0

    session_devs: List[float] = []
    within_residuals: List[float] = []
    for ses_map in by_person.values():
        p_all = [v for s_vals in ses_map.values() for v in s_vals]
        p_mean = float(np.mean(p_all))
        for s_vals in ses_map.values():
            s_mean = float(np.mean(s_vals))
            session_devs.append(s_mean - p_mean)
            if len(s_vals) >= 2:
                for v in s_vals:
                    within_residuals.append(v - s_mean)

    between_session_var = float(np.var(session_devs, ddof=1)) if len(session_devs) >= 2 else 0.0
    within_session_var = float(np.var(within_residuals, ddof=1)) if len(within_residuals) >= 2 else 0.0

    var_sum = between_person_var + between_session_var + within_session_var
    if var_sum > 1e-9:
        shares = {
            "between_person": round(100.0 * between_person_var / var_sum, 1),
            "between_session": round(100.0 * between_session_var / var_sum, 1),
            "within_session": round(100.0 * within_session_var / var_sum, 1),
        }
    else:
        shares = {"between_person": 0.0, "between_session": 0.0, "within_session": 0.0}

    return {
        "status": "exploratory",
        "n_observations": len(valid),
        "n_sessions": sum(len(m) for m in by_person.values()),
        "n_participants": len(by_person),
        "grand_mean": round(grand_mean, 1),
        "total_sd": round(total_sd, 1),
        "between_person_sd": round(math.sqrt(between_person_var), 1) if len(person_means) >= 2 else None,
        "between_session_sd": round(math.sqrt(between_session_var), 1) if len(session_devs) >= 2 else None,
        "within_session_sd": round(math.sqrt(within_session_var), 1) if len(within_residuals) >= 2 else None,
        "var_share_pct": shares,
    }


def compute_exploratory_loso_evaluation(observations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Within-person Leave-One-Session-Out exploratory model comparison (Slide 10 / RQ1).

    Compares:
      Model A (Time + Activity baseline) vs
      Model B (Time + Activity + Pre-prompt Eye features: EAR 120s, PERCLOS 60s, Blink rate)
    Strictly held-out by session_id to prevent same-session leakage.
    """
    usable = [
        o
        for o in observations
        if o.get("mental_fatigue_vas") is not None
        and o.get("session_id")
        and o.get("pre_ear_120s_mean") is not None
        and o.get("pre_perclos_60s") is not None
    ]
    sessions = sorted({str(o["session_id"]) for o in usable})
    if len(sessions) < 3 or len(usable) < 8:
        return {
            "status": "insufficient_data",
            "n_sessions_cv": len(sessions),
            "n_obs_cv": len(usable),
            "baseline_mae": None,
            "multimodal_mae": None,
            "mae_delta": None,
            "note": "Need >= 3 sessions and >= 8 eye-aligned observations for Leave-One-Session-Out CV.",
        }

    act_ids = [a["id"] for a in ACTIVITIES]

    def build_row(o: Dict[str, Any], include_eye: bool) -> List[float]:
        row = [float(o.get("elapsed_min") or 0.0)]
        act = o.get("activity") or "other"
        row.extend(1.0 if act == aid else 0.0 for aid in act_ids)
        if include_eye:
            row.append(float(o["pre_ear_120s_mean"]))
            row.append(float(o["pre_perclos_60s"]))
            row.append(float(o.get("pre_blink_rate") or 17.0))
        return row

    X_base = np.array([build_row(o, False) for o in usable], dtype=float)
    X_multi = np.array([build_row(o, True) for o in usable], dtype=float)
    y = np.array([float(o["mental_fatigue_vas"]) for o in usable], dtype=float)
    sids = np.array([str(o["session_id"]) for o in usable])

    base_errs: List[float] = []
    multi_errs: List[float] = []
    for hold_sid in sessions:
        train_mask = sids != hold_sid
        test_mask = sids == hold_sid
        if np.sum(train_mask) < 4 or np.sum(test_mask) == 0:
            continue
        for X_mat, err_bucket in ((X_base, base_errs), (X_multi, multi_errs)):
            scaler = StandardScaler()
            X_tr = scaler.fit_transform(X_mat[train_mask])
            X_te = scaler.transform(X_mat[test_mask])
            model = Ridge(alpha=5.0)
            model.fit(X_tr, y[train_mask])
            preds = np.clip(model.predict(X_te), 0.0, 100.0)
            err_bucket.extend(np.abs(preds - y[test_mask]).tolist())

    if not base_errs or not multi_errs:
        return {
            "status": "insufficient_data",
            "n_sessions_cv": len(sessions),
            "n_obs_cv": len(usable),
            "baseline_mae": None,
            "multimodal_mae": None,
            "mae_delta": None,
            "note": "Insufficient folds for LOSO evaluation.",
        }

    b_mae = round(float(np.mean(base_errs)), 2)
    m_mae = round(float(np.mean(multi_errs)), 2)
    delta = round(m_mae - b_mae, 2)
    return {
        "status": "exploratory_loso_cv",
        "n_sessions_cv": len(sessions),
        "n_obs_cv": len(usable),
        "baseline_mae": b_mae,
        "multimodal_mae": m_mae,
        "mae_delta": delta,
        "note": "Exploratory Leave-One-Session-Out Ridge CV (negative MAE delta favors adding eye features; small-N heuristic only).",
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
                "participant_id": participant_id,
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
                "pre_blink_rate": c.get("pre_blink_rate"),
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

    # 6. Recent session history summaries for drilldown
    checkins_by_session: Dict[str, int] = {}
    for c in completed:
        checkins_by_session[c["session_id"]] = checkins_by_session.get(c["session_id"], 0) + 1

    recent_sessions = []
    for s in sessions[:15]:
        sf = s.get("start_fatigue_anchor")
        ef = s.get("end_fatigue_anchor")
        delta_f = round(float(ef) - float(sf), 1) if (sf is not None and ef is not None) else None
        recent_sessions.append(
            {
                "session_id": s["session_id"],
                "started_at": s["started_at"],
                "status": s["status"],
                "activity": s["current_activity"],
                "active_min": round(float(s.get("active_duration_sec") or 0.0) / 60.0, 1),
                "paused_min": round(float(s.get("paused_duration_sec") or 0.0) / 60.0, 1),
                "breaks_count": int(s.get("breaks_count") or 0),
                "checkins_completed": checkins_by_session.get(s["session_id"], 0),
                "start_fatigue_anchor": sf,
                "end_fatigue_anchor": ef,
                "fatigue_delta": delta_f,
                "notes": s.get("notes") or "",
                "is_demo": bool(s.get("is_demo")),
            }
        )

    variance_decomp = compute_variance_decomposition(observations)
    loso_eval = compute_exploratory_loso_evaluation(observations)

    return {
        "participant_id": participant_id,
        "personal_mean_fatigue": round(personal_mean_fatigue, 1) if personal_mean_fatigue is not None else None,
        "observations": observations,
        "timetable": timetable,
        "associations": associations,
        "variance_decomposition": variance_decomp,
        "loso_evaluation": loso_eval,
        "feasibility": feasibility,
        "activity_summary": activity_summary,
        "recent_sessions": recent_sessions,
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
    """Cross-participant pilot study overview (mirrors Slide 10 multi-participant grid + variance decomposition)."""
    participants = db.list_participants()
    cohort = []
    all_obs: List[Dict[str, Any]] = []
    for p in participants:
        pid = p["participant_id"]
        prof = compute_personal_fatigue_profile(db, pid, include_demo=include_demo)
        if prof["feasibility"]["sessions_recorded"] > 0 or prof["observations"]:
            all_obs.extend(prof["observations"])
            cohort.append(
                {
                    "participant_id": pid,
                    "chronotype": p.get("chronotype", "intermediate"),
                    "ear_baseline": p.get("ear_baseline"),
                    "eye_consent_granted": bool(p.get("eye_consent_granted")),
                    "feasibility": prof["feasibility"],
                    "loso_evaluation": prof["loso_evaluation"],
                    "observations": prof["observations"],
                }
            )
    return {
        "participant_count": len(cohort),
        "total_sessions": sum(c["feasibility"]["sessions_recorded"] for c in cohort),
        "total_scheduled_prompts": sum(c["feasibility"]["scheduled_prompts"] for c in cohort),
        "total_usable_multimodal_obs": sum(c["feasibility"]["usable_multimodal_obs"] for c in cohort),
        "cohort_variance_decomposition": compute_variance_decomposition(all_obs),
        "cohort": cohort,
    }


def compute_pilot_readiness(db: AttuneDB, include_demo: bool = True) -> Dict[str, Any]:
    """Evaluate PPTX Slide 7 Stage-1 (2 participants x 2 days) & full-pilot feasibility gates."""
    participants = db.list_participants()
    sessions = db.list_sessions(include_demo=include_demo, limit=10000)
    checkins = db.list_checkins(include_demo=include_demo, limit=50000)
    pvt_runs = db.list_pvt_runs(include_demo=include_demo, limit=10000)

    sessions_by_pid: Dict[str, int] = {}
    for s in sessions:
        sessions_by_pid[s["participant_id"]] = sessions_by_pid.get(s["participant_id"], 0) + 1

    active_pids = sorted(sessions_by_pid.keys())
    active_p_rows = [p for p in participants if p["participant_id"] in sessions_by_pid]

    stage1_ready_pids = [pid for pid, cnt in sessions_by_pid.items() if cnt >= 2]
    morning_cnt = sum(1 for p in active_p_rows if p.get("chronotype") == "morning")
    evening_cnt = sum(1 for p in active_p_rows if p.get("chronotype") == "evening")
    consented_cnt = sum(1 for p in active_p_rows if p.get("eye_consent_granted"))
    calibrated_cnt = sum(1 for p in active_p_rows if p.get("ear_baseline") is not None)

    scheduled = [
        c for c in checkins if str(c.get("trigger_type", "")).startswith("scheduled_") or c.get("trigger_type") == "random"
    ]
    sched_completed = [c for c in scheduled if c["status"] == "completed"]
    primary_5m = [c for c in sched_completed if c.get("within_5min_primary") == 1]
    valid_ratios = [float(c["pre_valid_ratio"]) for c in scheduled if c.get("pre_valid_ratio") is not None]
    comp_secs = [float(c["completion_duration_sec"]) for c in checkins if c["status"] == "completed" and c.get("completion_duration_sec") is not None]
    q1_rts = [float(c["q1_rt_ms"]) / 1000.0 for c in checkins if c.get("q1_rt_ms") is not None]
    q2_rts = [float(c["q2_rt_ms"]) / 1000.0 for c in checkins if c.get("q2_rt_ms") is not None]
    q3_rts = [float(c["q3_rt_ms"]) / 1000.0 for c in checkins if c.get("q3_rt_ms") is not None]

    # Check record integrity (orphaned answering rows or unlinked session IDs)
    session_ids = {s["session_id"] for s in sessions}
    orphaned_answering = sum(1 for c in checkins if c["status"] == "answering")
    unmatched_session = sum(1 for c in checkins if c["session_id"] not in session_ids)

    mean_cam_pct = round(100.0 * float(np.mean(valid_ratios)), 1) if valid_ratios else None
    median_comp_sec = round(float(np.median(comp_secs)), 1) if comp_secs else None
    primary_5m_pct = round(100.0 * len(primary_5m) / len(sched_completed), 1) if sched_completed else None
    pvt_coverage_pct = round(100.0 * len(pvt_runs) / len(sessions), 1) if sessions else None

    gates = [
        {
            "id": "stage1_enrollment",
            "title_en": "Stage-1 Enrollment (≥ 2 participants × ≥ 2 days)",
            "title_zh": "第一阶段入组（≥ 2 名被试 × ≥ 2 天）",
            "status": "pass" if len(stage1_ready_pids) >= 2 else ("warn" if len(active_pids) >= 1 else "pending"),
            "detail": f"{len(stage1_ready_pids)} participant(s) with ≥2 sessions ({len(active_pids)} total active, {len(sessions)} sessions)",
        },
        {
            "id": "chronotype_balance",
            "title_en": "Chronotype Spread (Target ≥ 2 Morning, ≥ 2 Evening)",
            "title_zh": "作息类型覆盖（目标 ≥ 2 早型、≥ 2 晚型）",
            "status": "pass" if (morning_cnt >= 2 and evening_cnt >= 2) else ("warn" if (morning_cnt + evening_cnt) >= 1 else "pending"),
            "detail": f"Morning: {morning_cnt} · Evening: {evening_cnt} · Intermediate: {len(active_p_rows) - morning_cnt - evening_cnt}",
        },
        {
            "id": "consent_and_calibration",
            "title_en": "Informed Consent & Personal EAR Calibration",
            "title_zh": "本地隐私同意与个人 EAR 基线校准",
            "status": "pass" if (active_p_rows and consented_cnt == len(active_p_rows) and calibrated_cnt == len(active_p_rows)) else ("warn" if consented_cnt > 0 else "pending"),
            "detail": f"Consent: {consented_cnt}/{len(active_p_rows)} · Calibrated: {calibrated_cnt}/{len(active_p_rows)}",
        },
        {
            "id": "camera_valid_coverage",
            "title_en": "Pre-Prompt Camera Valid Coverage (Target ≥ 70%)",
            "title_zh": "提示前摄像头有效帧覆盖率（目标 ≥ 70%）",
            "status": "pass" if (mean_cam_pct is not None and mean_cam_pct >= 70.0) else ("warn" if mean_cam_pct is not None else "pending"),
            "detail": f"Mean valid ratio: {mean_cam_pct}% across {len(valid_ratios)} scheduled windows" if mean_cam_pct is not None else "No scheduled camera windows recorded yet",
        },
        {
            "id": "survey_burden_and_alignment",
            "title_en": "Survey Burden (≤ 30s) & Primary ≤ 5-Min Alignment",
            "title_zh": "作答负担（≤ 30s）与 5 分钟主窗对齐率",
            "status": "pass" if (median_comp_sec is not None and median_comp_sec <= 30.0 and (primary_5m_pct is None or primary_5m_pct >= 75.0)) else ("warn" if median_comp_sec is not None else "pending"),
            "detail": (
                f"Median survey: {median_comp_sec}s · ≤5m primary: {primary_5m_pct if primary_5m_pct is not None else '—'}%"
                + (f" · Item medians Q1/Q2/Q3: {round(float(np.median(q1_rts)),1) if q1_rts else '—'}s / {round(float(np.median(q2_rts)),1) if q2_rts else '—'}s / {round(float(np.median(q3_rts)),1) if q3_rts else '—'}s" if (q1_rts or q2_rts or q3_rts) else "")
            )
            if median_comp_sec is not None
            else "No completed surveys yet",
        },
        {
            "id": "record_integrity_and_pvt",
            "title_en": "Record Matching & Daily PVT-B Coverage",
            "title_zh": "数据记录对齐与每日 PVT-B 覆盖率",
            "status": "pass" if (orphaned_answering == 0 and unmatched_session == 0 and (pvt_coverage_pct or 0) >= 60.0) else ("warn" if (orphaned_answering > 0 or unmatched_session > 0 or sessions) else "pending"),
            "detail": f"Orphaned answering: {orphaned_answering} · Unmatched sessions: {unmatched_session} · PVT-B/session: {pvt_coverage_pct if pvt_coverage_pct is not None else '—'}%",
        },
    ]

    passed_count = sum(1 for g in gates if g["status"] == "pass")
    return {
        "overall_status": "ready" if passed_count == len(gates) else ("in_progress" if passed_count > 0 else "not_started"),
        "passed_gates": passed_count,
        "total_gates": len(gates),
        "gates": gates,
    }
