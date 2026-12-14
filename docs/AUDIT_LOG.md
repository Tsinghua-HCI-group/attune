# Attune Codebase Audit & Iteration Log

This document records systematic engineering, psychometric, privacy, vision-pipeline, statistical, and UX audits performed across the Attune codebase against Team 7's proposal (`认知疲劳开题-ppt.pdf`), pilot study deck (`Attune_Work_Session_Study_EN_Story_and_Notes.pptx`), evidence-based questionnaire (`Attune_Questionnaire_Evidence_Based.pdf`), and low-fidelity PC designs (`Attune — Low-Fidelity PC Design.zip`).

---

## Baseline Snapshot (`v0.1.0`)
- **Branch**: `dev_lky`
- **Baseline Tests**: 13 passed in `pytest` + headless Chrome E2E verification (`0` runtime errors).
- **Planned Audit Rounds**:
  1. **Round 1 — Psychometrics, Informed Consent, Break-Resume Context & Scheduler Robustness**
  2. **Round 2 — Vision Pipeline (EAR / PERCLOS), OpenCV Accuracy, Smoothing & Frame Backpressure**
  3. **Round 3 — Statistical Analytics (Variance Decomposition, Exploratory LOSO Eval), Session Drilldown & Research ZIP Codebook**
  4. **Round 4 — Complete Bilingual i18n, Desktop Notifications/Gentle Chime, Security & Accessibility Hardening**
  5. **Round 5 — Final Hardening, Deep Edge-Case Regression Suite & Full Headless Chrome Visual/Interactive Verification**

---

## Round 1 Audit (`v0.2.0`) — Psychometrics, Informed Consent, Break-Resume & Scheduler Robustness
### Findings Identified
1. **Consent Enforcement Gap**: `eye_signals_enabled` defaulted to `True` without requiring explicit recorded participant consent (`Questionnaire PDF p.3: 仅在同意后采集眼部特征，优先本地处理、可随时关闭`).
2. **Snooze Persistence & User Autonomy Gap**: `snooze_checkin()` previously mutated only in-memory state (lost on restart, no `snooze_count` logged for RQ3 burden), and the `Snoozed` widget badge was not clickable to answer early at a natural breakpoint.
3. **Return-to-Task Friction Gap**: User interviews (`认知疲劳开题-ppt.pdf` Slide 8, 3/6 participants; Persona 03 Jamie Wu) highlighted post-break resumption cost ("save context, next steps"), which was missing from pause/resume controls.
4. **Long-Session Random Schedule Exhaustion**: `random_20m` / `random_20_30m` pre-generated only 6 checkpoints (~2.5h), silently stopping prompts on longer sessions.
5. **Tick-Rate Dependent DB Flush**: `int(active_elapsed_sec) % 5 == 0` could over-flush at sub-second tick rates or skip flushes under jitter.
6. **Item-Level Timing Missing**: Only total `completion_duration_sec` was stored, preventing empirical verification of per-question duration targets (`Q1` 5–8s, `Q2+Q3` 8–12s).

### Changes & Verification
- Added schema migration (`_migrate_schema`), participant consent gate (`POST /api/consent/eye`), optional purge on revocation, break-resume bookmarks (`PATCH /api/session/bookmark`), persistent snooze + manual resume (`POST /api/checkins/{id}/resume-snooze`), per-question `q1_rt_ms/q2_rt_ms/q3_rt_ms`, monotonic 5s DB flush, and dynamic random schedule extension.
- **Result**: `pytest -v` -> **14 passed**, 0 warnings.

---

## Round 2 Audit (`v0.3.0`) — Vision Pipeline (EAR / PERCLOS), OpenCV Accuracy & Frame Backpressure
### Findings Identified
1. **Standby Gap `dt` Inflation Bug**: After camera standby (`> 1.5s` gap), `record_observation()` clamped `dt` to `1.0s` instead of nominal `0.15s`, over-weighting the first resumed frame by ~7x in `valid_sec` and `PERCLOS`.
2. **Eyeglasses False-Closure Bug in OpenCV Fallback**: When `haarcascade_eye_tree_eyeglasses.xml` missed eyes behind eyeglasses, `_process_with_opencv()` hardcoded `ear = closure_threshold * 0.78`, falsely reporting 100% closed eyes. Additionally, the old 70th-percentile vertical row ratio capped open-eye EAR at `~0.17`.
3. **Missing Drowsiness Differentiators**: Per Abe (2023), separating brief blinks (`< 150ms`) from prolonged closures (`>= 400ms`), recording mean blink duration, baseline-normalized `ear_baseline_delta`, and logging the exact `eye_perclos_definition` string are essential for valid pilot interpretation.
4. **Browser Frame Queue Risk**: `setInterval(..., 160)` could queue frames faster than a slow machine can decode/process them.

### Changes & Verification
- Re-engineered `_estimate_eye_patch_ear()` using interior-row iris span + vertical Sobel edge separation + anatomical eye-ROI fallback; added EMA face-box smoothing; clamped standby gap `dt = 0.15s`; persisted `pre_mean_blink_dur_ms`, `pre_prolonged_closures`, `pre_ear_baseline_delta`, `eye_perclos_definition`; added browser frame in-flight backpressure & Eye HUD inline consent banner.
- **Result**: `pytest -v` -> **16 passed**, 0 warnings (verified OpenCV open `0.344` vs closed `0.112` discrimination, standby `dt` clamp, prolonged closure detection, and short-blink exclusion).

---

## Round 3 Audit (`v0.4.0`) — Statistical Rigor, Session History Drilldown & Research Export Reproducibility
### Findings Identified
1. **Missing Uncertainty / Variance Separation (PPTX Slide 10)**: The pilot analysis plan specifically requires separating between-person, between-session, and within-session variation; previously only raw scatter points and pairwise correlations were computed.
2. **Missing Multimodal Added-Value Evaluation (RQ1 & Questionnaire PDF p.3)**: No held-out-session comparison existed to test whether adding eye features improves prediction beyond elapsed time and activity alone.
3. **Missing Session-Level Drilldown & Notes**: Participants could not inspect individual session start→end fatigue deltas, break counts, or annotate contextual notes (e.g., sleep quality, urgent deadline).
4. **Fragmented Research Export**: Exporting 5 separate CSVs lacked a unified codebook (`DATA_DICTIONARY.md`) clarifying scale direction (`attention_raw` vs `7 - raw`), missingness semantics, and calibrated PERCLOS definition.

### Changes & Verification
- Added `compute_variance_decomposition()`, `compute_exploratory_loso_evaluation()` (Leave-One-Session-Out Ridge CV), `attune/codebook.py` (`DATA_DICTIONARY.md` + `GET /api/export/bundle.zip`), `PATCH /api/sessions/{id}/notes`, UI cards in Personal Timetable & Pilot Study tabs, and `multimodal_perclos_vs_fatigue.png` in CLI report generator.
- **Result**: `pytest -v` -> **16 passed**, 0 warnings (verified variance share sum ≈ 100%, 6-fold LOSO CV execution, ZIP codebook contents, and dual matplotlib plot generation).

---

## Round 4 Audit (`v0.5.0`) — Security/Error Middleware, Low-Interruption Notifications, Complete i18n & A11y
### Findings Identified
1. **HTTP 500 on Malformed Inputs**: Malformed JSON, invalid base64 frames, missing PVT fields, or unsafe `participant_id` strings could throw unhandled exceptions (`500`) instead of returning structured `400` responses; API responses lacked `Cache-Control: no-store` and standard security headers.
2. **Unwired Notification Toggles**: Round 1 added `desktop_notifications_enabled` and `gentle_chime_enabled` in Settings, but `checkin_prompt` did not yet trigger Web Notifications (when hidden) or the optional WebAudio chime.
3. **Partial Bilingual Coverage**: Switching language to `zh` updated the check-in cards and Focus Widget, while topbar tabs, widget subbar, privacy footer, and Timetable headers remained English-only.
4. **Action Race Conditions & Reduced Motion**: Rapid double-clicking Start/End/Check-in had no in-flight lock, and animations did not check `prefers-reduced-motion`.

### Changes & Verification
- Added `attune_security_and_error_middleware`, `_read_json_dict()`, strict parameter bounds validation, Web Notification + subtle WebAudio chime wiring, `syncChromeLanguage()`, bilingual dashboard headers, `@media (prefers-reduced-motion: reduce)`, and `withActionLock()`.
- **Result**: `pytest -v` -> **17 passed**, 0 warnings (added `test_api_security_headers_and_input_validation`).

---

## Round 5 Audit (`v0.6.0`) — Restart Recovery, Legacy Migration, Version Parity & Final Browser E2E
### Findings Identified
1. **Snooze Wake-Timer Lost on Server Restart**: `_restore_if_active()` restored a snoozed check-in row, but left `_snooze_until_s = None`, preventing automatic 5-minute wake-up after a restart; `snooze_checkin()` also wrote wall-clock ISO timestamps instead of session-clock timestamps.
2. **Version String Drift**: `pyproject.toml`, `attune/__init__.py`, `index.html`, and `app.js` had diverged (`0.1.0` vs `v0.5`).
3. **Missing Legacy Migration & Zero-Variance Regression Coverage**: No automated test previously verified upgrading a real v0.1 SQLite file in place or handling zero-variance cohorts without division-by-zero.

### Changes & Verification
- Fixed `_restore_if_active()` & `snooze_checkin()` clock-consistent snooze wake-up recovery; unified version (`0.6.0`) across backend and frontend bootstrap; added `tests/test_edge_cases.py` (legacy v0.1 migration, server restart recovery, zero-variance/codebook integrity); refreshed `README.md`.
- **Static Checks**: `py_compile` across all Python modules + `node --check` across all 11 ES modules -> 0 syntax errors.
- **Automated Tests**: `pytest -v` -> **20 passed**, 0 warnings.
- **Headless Chrome E2E**: Full interactive verification of Consent Gate, Break-Resume Bookmark, Persistent Snooze + Click-to-Reopen, Q1/Q2/Q3 + per-item RTs, LOSO CV & Recent Sessions, Cohort Variance Decomposition, Research ZIP + Codebook download, and Eye HUD prolonged-closure metrics -> 0 runtime errors.

---

## Round 6 Audit (`v0.7.0`) — Multi-Participant Isolation, AI Agent Stage & Frontend Re-Render Stability
### Findings Identified
1. **Cross-Participant Session Contamination Bug**: `SessionManager` read `settings["participant_id"]` dynamically during `pause/resume/end/check-in/eye-sample/calibration`; switching the topbar viewer to inspect another participant mid-session misattributed live events to the viewed participant.
2. **Orphaned `"answering"` Rows on Session End**: `end_session()` only closed `"pending"` / `"snoozed"` check-ins, leaving an in-progress `"answering"` prompt permanently stuck if the user stopped the session before clicking Done.
3. **Slide 9 Camera-Off Override by Preview**: If `preview_camera_requested` was on when a scheduled prompt fired, `camera_phase` stayed `live_preview` instead of switching OFF (`await_response`).
4. **UI Re-Render Friction & Shortcut Bypass**: Toggling any option inside Settings collapsed the `<details>` accordion; background updates could clobber active typing in `#fw-bookmark-input`; pressing `C` in Eye HUD bypassed the consent gate check.
5. **Unexposed `agent_stage` & Context Event Stream**: `AGENT_STAGES` existed in backend config & DB schema (Questionnaire PDF p.2–3), but had no Focus Widget selector and no visible event stream in the Study tab.

### Changes & Verification
- Added `active_participant_id` locking across `SessionManager` & calibration completion; resolved `"answering"` rows on `end_session()`; paused `live_preview` on scheduled prompts; preserved Settings accordion & bookmark input focus; routed `C` shortcut through `onStartCalibration`; added inline `Agent Stage` selector and `Work Context & Breakpoint Event Stream` panel.
- **Result**: `pytest -v` -> **22 passed**, 0 warnings (added `test_multi_participant_switch_never_contaminates_active_session` & `test_scheduled_prompt_overrides_live_preview_per_slide9`).

---

## Round 7 Audit (`v0.8.0`) — Staged Enrollment Pilot Readiness Gates & PVT-B Immediate Feedback
### Findings Identified
1. **No Automated Stage-1 Feasibility Gate Check (PPTX Slide 7)**: The pilot study plan explicitly requires verifying the first 2 participants across 2 days (timing, camera valid data, survey burden, chronotype spread, record matching) before enrolling participants 3–6; previously researchers had to inspect raw tables manually.
2. **PVT-B Immediate Post-Run Feedback Missing**: After finishing a 3-min PVT-B (or 30s Demo), only a fleeting toast appeared while the arena reset without a structured summary of Median RT, `1/RT`, fastest/slowest 10%, lapses, and false starts.

### Changes & Verification
- Added `compute_pilot_readiness()`, `GET /api/insights/readiness`, Staged Enrollment Readiness Checklist UI card (6 gates with `PASS / CHECK / PENDING` status), and immediate post-run PVT-B KPI summary cards.
- **Result**: `pytest -v` -> **22 passed**, 0 warnings (verified empty DB -> `0/6 not_started` and seeded 6-participant pilot DB -> `6/6 ready`).

---

## Round 8 Audit (`v0.9.0`) — Deep Database Diagnostics, Offline QA Validator CLI & Full v0.9 Browser E2E
### Findings Identified
1. **No Deep Storage Integrity Endpoint**: `/api/health` only verified HTTP liveness without checking SQLite `PRAGMA integrity_check`, WAL mode, disk usage, or orphaned rows.
2. **No Standalone Offline Pre-Analysis QA Validator**: Researchers needed a one-command script to verify participant `.db` files for psychometric scale bounds, timestamp ordering, and Stage-1 pilot readiness prior to running statistical scripts.
3. **Critical Chronotype Overwrite Bugs (caught by offline QA validator & Chrome E2E!)**: Both `AttuneDB._ensure_default_settings()` and `AttuneDB.update_settings({"participant_id": ...})` passed the stale default `chronotype` (`"intermediate"`) into `ensure_participant()`, silently overwriting `"morning"` / `"evening"` chronotypes whenever the server restarted, an export script ran, or a researcher switched participants in the topbar dropdown.

### Changes & Verification
- Fixed `AttuneDB._ensure_default_settings()` and `AttuneDB.update_settings()` to preserve recorded participant chronotypes and mirror the switched participant's true chronotype into settings; added `AttuneDB.get_diagnostics()`, `GET /api/diagnostics/health-deep`, and `scripts/verify_pilot_data.py`; unified version to `0.9.0` across backend, frontend, and `README.md`.
- **Static Checks**: `py_compile` across all Python files + `node --check` across all 11 ES modules -> 0 syntax errors.
- **Automated Tests**: `pytest -v` -> **22 passed**, 0 warnings (including deep health endpoint, readiness endpoint, and offline QA validator CLI on seeded pilot DB).
- **Headless Chrome E2E (`v0.9.0`)**: Verified `AI Collaboration` inline `Agent Stage` selector, Settings `<details>` accordion persistence across toggles, multi-participant `Recording: P01` pill isolation, 6/6 Staged Enrollment Pilot Readiness Gates card, Work Context Event Stream, and 0 uncaught runtime errors.
