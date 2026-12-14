"""Tests for EAR geometry, PERCLOS missing-frame invariant, calibration, and OpenCV vision pipeline."""

from __future__ import annotations

import numpy as np

from attune.vision import EyeSignalEngine, compute_ear_from_6_points


def test_ear_geometry_open_vs_closed() -> None:
    # Open eye: width = 10, vertical heights = 3.2 each -> EAR = (3.2 + 3.2) / 20 = 0.32
    open_pts = [(0.0, 0.0), (3.0, 1.6), (7.0, 1.6), (10.0, 0.0), (7.0, -1.6), (3.0, -1.6)]
    ear_open = compute_ear_from_6_points(open_pts)
    assert abs(ear_open - 0.32) < 1e-6

    # Closed eye: width = 10, vertical heights = 0.6 each -> EAR = 0.06
    closed_pts = [(0.0, 0.0), (3.0, 0.3), (7.0, 0.3), (10.0, 0.0), (7.0, -0.3), (3.0, -0.3)]
    ear_closed = compute_ear_from_6_points(closed_pts)
    assert abs(ear_closed - 0.06) < 1e-6
    assert ear_closed < ear_open * 0.3


def test_missing_frames_never_counted_as_closed_eyes() -> None:
    engine = EyeSignalEngine(ear_baseline=0.30, ear_closure_ratio=0.72)  # threshold = 0.216
    t0 = 1000.0
    # 10s of open eyes (valid, EAR=0.31), 10s of away/missing (invalid), 5s of closed eyes (valid, EAR=0.14)
    # Valid total = 15s (minus tiny init dt); closed valid = 5s -> PERCLOS should be ~33.3%, NOT 60%!
    for i in range(100):
        engine.record_observation(0.31, 0.31, is_valid=True, facing_screen=True, timestamp_s=t0 + i * 0.1)
    for i in range(100, 200):
        engine.record_observation(None, None, is_valid=False, facing_screen=False, timestamp_s=t0 + i * 0.1)
    for i in range(200, 250):
        tel = engine.record_observation(0.14, 0.14, is_valid=True, facing_screen=True, timestamp_s=t0 + i * 0.1)

    summary = engine.summarize_pre_prompt(prompt_ts_s=t0 + 25.0, primary_window_sec=120.0, camera_enabled=True)
    assert 0.55 <= summary["pre_valid_ratio"] <= 0.65
    assert 30.0 <= summary["pre_perclos_60s"] <= 36.5
    assert summary["eye_quality_flag"] == "ok"
    assert tel["valid_sec_60s"] >= 14.5


def test_personal_calibration_updates_threshold() -> None:
    engine = EyeSignalEngine(ear_baseline=0.31, ear_closure_ratio=0.70)
    t0 = 2000.0
    engine.start_calibration(duration_sec=2.0)
    engine._cal_started_s = t0
    last_tel = None
    for i in range(25):
        # User with naturally wider eyes (EAR ~ 0.36) plus one brief blink (0.12)
        ear = 0.12 if i == 10 else 0.36
        last_tel = engine.record_observation(ear, ear, is_valid=True, facing_screen=True, timestamp_s=t0 + i * 0.1)

    assert last_tel is not None
    assert last_tel["calibrating"] is False
    assert abs(engine.ear_baseline - 0.36) < 0.01
    assert abs(engine.closure_threshold - round(0.36 * 0.70, 4)) < 0.005


def test_camera_off_and_blank_frame_handling() -> None:
    engine = EyeSignalEngine()
    blank = np.zeros((240, 320, 3), dtype=np.uint8)
    tel = engine.process_bgr_frame(blank, phase="live", timestamp_s=3000.0)
    assert tel["is_valid"] is False
    assert tel["is_closed"] is False
    assert tel["facing_screen"] is False

    off_sum = engine.summarize_pre_prompt(prompt_ts_s=3001.0, primary_window_sec=120.0, camera_enabled=False)
    assert off_sum["eye_quality_flag"] == "camera_off"
    assert off_sum["pre_perclos_60s"] is None


def test_standby_gap_dt_clamp_and_prolonged_closures() -> None:
    engine = EyeSignalEngine(ear_baseline=0.30, ear_closure_ratio=0.72, exclude_short_blinks=True)
    # First frame at t=100, then 10-minute standby gap -> frame at t=700 must NOT inflate valid_sec by 1.0s
    engine.record_observation(0.31, 0.31, is_valid=True, facing_screen=True, timestamp_s=100.0)
    tel_after_gap = engine.record_observation(0.31, 0.31, is_valid=True, facing_screen=True, timestamp_s=700.0)
    assert tel_after_gap["valid_sec_60s"] <= 0.25

    # Simulate one short blink (100ms, excluded from PERCLOS) and one prolonged closure (500ms, counted!)
    t = 700.1
    for _ in range(10):  # 1.0s open
        engine.record_observation(0.31, 0.31, is_valid=True, facing_screen=True, timestamp_s=t)
        t += 0.1
    # Short blink: 100ms closed -> excluded when exclude_short_blinks=True
    engine.record_observation(0.14, 0.14, is_valid=True, facing_screen=True, timestamp_s=t)
    t += 0.1
    engine.record_observation(0.31, 0.31, is_valid=True, facing_screen=True, timestamp_s=t)
    t += 0.1
    # Prolonged slow closure: 500ms closed -> triggers prolonged_closure_event
    for _ in range(5):
        engine.record_observation(0.13, 0.13, is_valid=True, facing_screen=True, timestamp_s=t)
        t += 0.1
    tel_end = engine.record_observation(0.31, 0.31, is_valid=True, facing_screen=True, timestamp_s=t)

    assert tel_end["prolonged_closures_60s"] == 1
    assert tel_end["mean_blink_dur_ms_60s"] is not None
    summary = engine.summarize_pre_prompt(prompt_ts_s=t + 0.1, primary_window_sec=60.0, camera_enabled=True)
    assert summary["pre_prolonged_closures"] == 1
    assert summary["pre_ear_baseline_delta"] is not None
    assert "excl_short_blinks" in summary["eye_perclos_definition"]


def test_opencv_open_vs_closed_eye_patch_discrimination() -> None:
    import cv2

    engine = EyeSignalEngine()
    open_eye = np.full((60, 100), 215, dtype=np.uint8)
    cv2.circle(open_eye, (50, 30), 16, 35, -1)
    cv2.ellipse(open_eye, (50, 30), (34, 17), 0, 0, 360, 60, 2)

    closed_eye = np.full((60, 100), 200, dtype=np.uint8)
    cv2.line(closed_eye, (15, 30), (85, 30), 45, 2)

    ear_open = engine._estimate_eye_patch_ear(open_eye)
    ear_closed = engine._estimate_eye_patch_ear(closed_eye)
    assert ear_open >= 0.27
    assert ear_closed <= 0.17
    assert ear_open > ear_closed + 0.12

